# 任务：SheFitOps 阶段 3A — 03 Agent 层（4 个专职子 Agent 独立闭环）

请确认阶段 2 已验收通过，并先阅读 `AGENTS.md`、`docs/DATA_CONTRACTS.md` 与 `skills/*/SKILL.md`。

## 本阶段目标
独立实现并验证 4 个专职子 Agent（`product_research`、`listing_optimize`、`creative_pack`、`ads_diagnosis`）及其确定性 Guardrails + 带错定向重写（本阶段暂不做主 Agent 并行 DAG 与审批流，留到 3B）。

## 需要完成的具体工作
1. **严格 Pydantic 输出 Schema（`backend/app/agents/schemas.py`）**：
   - 对齐 `docs/DATA_CONTRACTS.md` 第 5 节的 `OpportunityReport`、`ListingDraft`、`CreativePack`、`AdsPlan`。
   - 强化字段约束：标题 ≤ 200、bullet ≤ 250、`ad_headline` ≤ 80、`channel_allocations` 非 `pause` 时求和在 `99.9..100.1`。
2. **确定性 Guardrails 校验器（`backend/app/agents/guardrails.py`）**：
   - Pydantic 结构与字符数校验。
   - 复用 `rules_service.scan_compliance` 扫描所有英文文案，区分 `BLOCK`（阻断重写）与 `WARN`（保留提示）。
   - 反幻觉引用核对：文中引用的 `review_id` 必须属于节点 1 工具返回集合；文中或 `claimed_percentages` 中的百分比必须与统计指标在容差 `±0.5%` 内一致。
   - 样本不足保护：当 `insufficient_evidence=true` 时，禁止输出具体百分比断言。
3. **公共执行外壳（`backend/app/agents/runner_base.py`）**：
   - 动态调用 `skill_loader.load_skill(skill_key)` 注入系统规范。
   - 首稿结果保存到 `first_attempt_json`，每次失败的原因、命中规则与非法字段写入 `validation_history_json`。
   - 业务校验失败时，将**具体报错明细 + 替代建议**拼入 Feedback Prompt 定向重写（上限 `LLM_MAX_BUSINESS_RETRIES=2`）；仍未过则输出 `status="NEEDS_HUMAN"`。
   - 每次调用均通过 `llm_client` 记录 Token、费用、耗时到 `agent_runs`。
4. **4 个专职子 Agent 实现（`backend/app/agents/subagents/`）**：
   - `product_research.py`（仅授 `get_market_signals`, `get_sku_pain_points`, `get_sku_inventory`, `search_kb`）
   - `listing_optimize.py`（仅授 `search_kb` + 上游 `research_brief`）
   - `creative_pack.py`（仅授 `search_kb` + 上游 `research_brief`）
   - `ads_diagnosis.py`（仅授 `get_ads_performance`, `get_sku_inventory`, `search_kb` + 上游产物）
5. **CLI 调试命令 + 单测（`backend/tests/test_subagents.py`）**：
   - 支持 Mock LLM 响应来稳定测试：首稿命中 `b.u.r.n f.a.t` → 拦截 → 重写通过且留存 `first_attempt_json`；伪造 `REV-FAKE-9999` → 拦截；连续 3 次违规 → `NEEDS_HUMAN`；`SW-SWIM-002`（<5 条评论）→ `insufficient_evidence=true`；广告预算之和 ≠ 100% → 拦截重写。
   - 若 `.env` 已配置真实 LLM Key，额外实跑 1 个 SKU 并贴真实输出与成本摘要。

## 硬验收标准
- 4 个子 Agent 可单独通过 CLI/单测跑通
- `ruff check backend` 与 `pytest backend/tests` 全绿
