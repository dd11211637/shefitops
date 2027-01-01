import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.guardrails import (
    build_retry_feedback_prompt,
    extract_json_object,
    validate_subagent_output,
)
from app.core.config import get_settings
from app.core.enums import StepStatus
from app.harness.llm_client import LLMClient
from app.harness.skill_loader import load_skill


@dataclass(slots=True)
class SubAgentResult:
    agent_name: str
    skill_key: str
    skill_version: str
    status: str
    output_json: dict[str, Any] | None = None
    first_attempt_json: dict[str, Any] | None = None
    validation_history_json: list[dict[str, Any]] = field(default_factory=list)
    tool_calls_json: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: Decimal = Decimal("0")
    latency_ms: int = 0
    retry_count: int = 0
    rag_fallback: str | None = None
    error_reason: str | None = None
    warns: list[dict[str, Any]] = field(default_factory=list)
    review_status: str | None = None
    violation_convergence: list[dict[str, Any]] = field(default_factory=list)
    final_violations: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_name": self.agent_name,
            "skill_key": self.skill_key,
            "skill_version": self.skill_version,
            "status": self.status,
            "review_status": self.review_status,
            "output_json": self.output_json,
            "first_attempt_json": self.first_attempt_json,
            "validation_history_json": self.validation_history_json,
            "violation_convergence": self.violation_convergence,
            "final_violations": self.final_violations,
            "tool_calls_json": self.tool_calls_json,
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cost_usd": float(self.cost_usd),
            "latency_ms": self.latency_ms,
            "retry_count": self.retry_count,
            "rag_fallback": self.rag_fallback,
            "error_reason": self.error_reason,
            "warns": self.warns,
        }


def run_structured_subagent(
    db: Session,
    *,
    agent_name: str,
    skill_key: str,
    schema_cls: type[BaseModel],
    user_payload: dict[str, Any],
    tool_calls: list[dict[str, Any]],
    category: str = "all",
    platform: str = "all",
    valid_review_ids: set[str] | None = None,
    allowed_percentages: set[float] | None = None,
    insufficient_evidence: bool | None = None,
    inventory_risk_level: str | None = None,
    return_rate_pct: float | None = None,
    bad_review_rate_pct: float | None = None,
    rag_fallback: str | None = None,
    llm_client: LLMClient | None = None,
    plan_id: int | None = None,
    step_id: int | None = None,
    store_id: int | None = None,
    sku_id: int | None = None,
    created_by: int | None = None,
    extra_instructions: str | None = None,
    max_retries: int | None = None,
) -> SubAgentResult:
    """Common subagent execution shell with dynamic Skill loading & targeted Guardrails retry."""
    settings = get_settings()
    loaded_skill = load_skill(db, skill_key)
    client = llm_client or LLMClient()

    schema_json = json.dumps(schema_cls.model_json_schema(), ensure_ascii=False)
    system_prompt = (
        f"You are the SheFitOps '{agent_name}' specialist agent.\n"
        f"Follow the active Skill SOP strictly:\n\n{loaded_skill.body_md}\n\n"
        f"OUTPUT CONTRACT:\n"
        f"- Return ONLY a single valid JSON object conforming strictly to this JSON Schema:\n"
        f"{schema_json}\n"
        f"- Do not wrap in prose or markdown explanations outside the JSON.\n"
        f"- Never fabricate review_ids, percentages, or certifications."
    )
    if extra_instructions:
        system_prompt += f"\n\nADDITIONAL CONSTRAINTS:\n{extra_instructions}"

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                "Produce the required JSON output based strictly on the following verified tool "
                "evidence and upstream context:\n"
                + json.dumps(user_payload, ensure_ascii=False, indent=2)
            ),
        },
    ]

    max_business_retries = (
        max(0, int(max_retries)) if max_retries is not None else settings.llm_max_business_retries
    )
    first_attempt_json: dict[str, Any] | None = None
    validation_history: list[dict[str, Any]] = []
    violation_convergence: list[dict[str, Any]] = []
    last_issues_dicts: list[dict[str, Any]] = []
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = Decimal("0")
    total_latency_ms = 0
    last_model = settings.llm_model
    last_issues_summary = ""

    for attempt in range(max_business_retries + 1):
        try:
            resp = client.chat_completion(
                messages=messages,
                response_format={"type": "json_object"},
                db=db,
                plan_id=plan_id,
                step_id=step_id,
                store_id=store_id,
                sku_id=sku_id,
                run_scope=agent_name,
                rag_fallback=rag_fallback,
                created_by=created_by,
            )
        except Exception as exc:
            err_issue = {
                "code": "LLM_CALL_ERROR",
                "severity": "BLOCK",
                "field": "root",
                "message": str(exc),
                "suggestion": "Retry or escalate for human review.",
                "rule_code": "",
                "matched_text": "",
            }
            validation_history.append(
                {
                    "attempt": attempt + 1,
                    "passed": False,
                    "issues": [err_issue],
                    "warns": [],
                }
            )
            violation_convergence.append(
                {
                    "attempt": attempt + 1,
                    "violation_count": 1,
                    "rule_codes": ["LLM_CALL_ERROR"],
                    "matched_terms": [],
                    "passed": False,
                }
            )
            return SubAgentResult(
                agent_name=agent_name,
                skill_key=loaded_skill.skill_key,
                skill_version=loaded_skill.version,
                status=StepStatus.NEEDS_HUMAN.value,
                review_status="needs_human_review",
                output_json=None,
                first_attempt_json=first_attempt_json,
                validation_history_json=validation_history,
                violation_convergence=violation_convergence,
                final_violations=[err_issue],
                tool_calls_json=tool_calls,
                model=last_model,
                prompt_tokens=total_prompt_tokens,
                completion_tokens=total_completion_tokens,
                cost_usd=total_cost_usd,
                latency_ms=total_latency_ms,
                retry_count=attempt,
                rag_fallback=rag_fallback,
                error_reason=f"LLM execution failed on attempt {attempt + 1}: {exc}",
            )

        last_model = resp.model
        total_prompt_tokens += resp.prompt_tokens
        total_completion_tokens += resp.completion_tokens
        total_cost_usd += resp.cost_usd
        total_latency_ms += resp.latency_ms

        if attempt == 0:
            try:
                first_attempt_json = extract_json_object(resp.content)
            except Exception:
                first_attempt_json = {"_raw_text": resp.content}

        guard = validate_subagent_output(
            db,
            schema_cls=schema_cls,
            raw_output=resp.content,
            category=category,
            platform=platform,
            valid_review_ids=valid_review_ids,
            allowed_percentages=allowed_percentages,
            insufficient_evidence=insufficient_evidence,
            inventory_risk_level=inventory_risk_level,
            return_rate_pct=return_rate_pct,
            bad_review_rate_pct=bad_review_rate_pct,
        )

        issue_dicts = [iss.to_dict() for iss in guard.issues]
        last_issues_dicts = issue_dicts
        validation_history.append(
            {
                "attempt": attempt + 1,
                "passed": guard.passed,
                "issues": issue_dicts,
                "warns": guard.warns,
            }
        )
        violation_convergence.append(
            {
                "attempt": attempt + 1,
                "violation_count": len(guard.issues),
                "rule_codes": [
                    iss.rule_code or iss.code for iss in guard.issues
                ],
                "matched_terms": [
                    iss.matched_text for iss in guard.issues if iss.matched_text
                ],
                "passed": guard.passed,
            }
        )

        if guard.passed and guard.parsed_payload is not None:
            return SubAgentResult(
                agent_name=agent_name,
                skill_key=loaded_skill.skill_key,
                skill_version=loaded_skill.version,
                status=StepStatus.SUCCEEDED.value,
                review_status="passed",
                output_json=guard.parsed_payload,
                first_attempt_json=first_attempt_json,
                validation_history_json=validation_history,
                violation_convergence=violation_convergence,
                final_violations=[],
                tool_calls_json=tool_calls,
                model=last_model,
                prompt_tokens=total_prompt_tokens,
                completion_tokens=total_completion_tokens,
                cost_usd=total_cost_usd,
                latency_ms=total_latency_ms,
                retry_count=attempt,
                rag_fallback=rag_fallback,
                warns=guard.warns,
            )

        last_issues_summary = "; ".join(f"[{i.code}] {i.message}" for i in guard.issues)
        if attempt < max_business_retries:
            messages.append({"role": "assistant", "content": resp.content})
            messages.append({"role": "user", "content": build_retry_feedback_prompt(guard.issues)})

    return SubAgentResult(
        agent_name=agent_name,
        skill_key=loaded_skill.skill_key,
        skill_version=loaded_skill.version,
        status=StepStatus.NEEDS_HUMAN.value,
        review_status="needs_human_review",
        output_json=None,
        first_attempt_json=first_attempt_json,
        validation_history_json=validation_history,
        violation_convergence=violation_convergence,
        final_violations=last_issues_dicts,
        tool_calls_json=tool_calls,
        model=last_model,
        prompt_tokens=total_prompt_tokens,
        completion_tokens=total_completion_tokens,
        cost_usd=total_cost_usd,
        latency_ms=total_latency_ms,
        retry_count=max_business_retries,
        rag_fallback=rag_fallback,
        error_reason=(
            f"Guardrails failed after {max_business_retries} retries: {last_issues_summary}"
        ),
    )
