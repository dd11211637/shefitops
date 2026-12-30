import logging
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI, RateLimitError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.db.models import AgentRun

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class LLMResponse:
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    latency_ms: int
    retry_count: int
    trace_id: str


def compute_token_cost_usd(prompt_tokens: int, completion_tokens: int) -> Decimal:
    settings = get_settings()
    in_cost = (Decimal(prompt_tokens) / Decimal(1_000_000)) * Decimal(
        str(settings.llm_input_cost_per_1m_usd)
    )
    out_cost = (Decimal(completion_tokens) / Decimal(1_000_000)) * Decimal(
        str(settings.llm_output_cost_per_1m_usd)
    )
    return (in_cost + out_cost).quantize(Decimal("0.000001"))


class LLMClient:
    """Unified OpenAI-compatible LLM client with backoff retries, cost tracking, and DB logging."""

    def __init__(self, *, client: OpenAI | None = None) -> None:
        self._settings = get_settings()
        self._client = client

    def _get_client(self) -> OpenAI:
        if self._client is not None:
            return self._client
        if not self._settings.llm_api_key.strip():
            raise AppError(
                error_code=ErrorCode.LLM_UNAVAILABLE,
                message="LLM_API_KEY is not configured",
                status_code=503,
            )
        self._client = OpenAI(
            api_key=self._settings.llm_api_key,
            base_url=self._settings.llm_base_url,
            timeout=self._settings.llm_timeout_sec,
            max_retries=0,  # Managed explicitly below for structured retry accounting
        )
        return self._client

    def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_format: dict[str, Any] | None = None,
        db: Session | None = None,
        plan_id: int | None = None,
        step_id: int | None = None,
        store_id: int | None = None,
        sku_id: int | None = None,
        run_scope: str = "sub_agent",
        rag_fallback: str | None = None,
        created_by: int | None = None,
        trace_id: str | None = None,
    ) -> LLMResponse:
        target_model = model or self._settings.llm_model
        run_trace_id = trace_id or f"llm_{uuid.uuid4().hex[:20]}"
        max_retries = self._settings.llm_max_net_retries
        started = time.perf_counter()

        last_exc: Exception | None = None
        retry_count = 0

        for attempt in range(max_retries + 1):
            try:
                client = self._get_client()
                kwargs: dict[str, Any] = {
                    "model": target_model,
                    "messages": messages,
                    "temperature": temperature,
                }
                if response_format is not None:
                    kwargs["response_format"] = response_format

                completion = client.chat.completions.create(**kwargs)
                elapsed_ms = int((time.perf_counter() - started) * 1000)

                content = completion.choices[0].message.content or ""
                usage = completion.usage
                prompt_tokens = int(usage.prompt_tokens) if usage and usage.prompt_tokens else 0
                completion_tokens = (
                    int(usage.completion_tokens) if usage and usage.completion_tokens else 0
                )
                cost_usd = compute_token_cost_usd(prompt_tokens, completion_tokens)

                if db is not None:
                    db.add(
                        AgentRun(
                            trace_id=run_trace_id,
                            plan_id=plan_id,
                            step_id=step_id,
                            store_id=store_id,
                            sku_id=sku_id,
                            run_scope=run_scope,
                            model=target_model,
                            prompt_tokens=prompt_tokens,
                            completion_tokens=completion_tokens,
                            cost_usd=cost_usd,
                            latency_ms=elapsed_ms,
                            retry_count=retry_count,
                            rag_fallback=rag_fallback,
                            status="SUCCEEDED",
                            created_by=created_by,
                        )
                    )
                    db.flush()

                return LLMResponse(
                    content=content,
                    model=target_model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cost_usd=cost_usd,
                    latency_ms=elapsed_ms,
                    retry_count=retry_count,
                    trace_id=run_trace_id,
                )
            except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
                last_exc = exc
                if attempt < max_retries:
                    retry_count += 1
                    sleep_sec = 2**attempt
                    logger.warning(
                        "Transient LLM error (%s), retry %d/%d after %ds",
                        type(exc).__name__,
                        retry_count,
                        max_retries,
                        sleep_sec,
                    )
                    time.sleep(sleep_sec)
                    continue
                break
            except APIStatusError as exc:
                last_exc = exc
                if exc.status_code >= 500 and attempt < max_retries:
                    retry_count += 1
                    sleep_sec = 2**attempt
                    logger.warning(
                        "LLM 5xx error (%s), retry %d/%d after %ds",
                        exc.status_code,
                        retry_count,
                        max_retries,
                        sleep_sec,
                    )
                    time.sleep(sleep_sec)
                    continue
                break
            except AppError:
                raise
            except Exception as exc:
                last_exc = exc
                break

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        if db is not None:
            db.add(
                AgentRun(
                    trace_id=run_trace_id,
                    plan_id=plan_id,
                    step_id=step_id,
                    store_id=store_id,
                    sku_id=sku_id,
                    run_scope=run_scope,
                    model=target_model,
                    prompt_tokens=0,
                    completion_tokens=0,
                    cost_usd=Decimal("0"),
                    latency_ms=elapsed_ms,
                    retry_count=retry_count,
                    rag_fallback=rag_fallback,
                    status="FAILED",
                    error_reason=str(last_exc),
                    created_by=created_by,
                )
            )
            db.flush()

        raise AppError(
            error_code=ErrorCode.LLM_UNAVAILABLE,
            message=f"LLM request failed after {retry_count} retries: {last_exc}",
            status_code=503,
        ) from last_exc
