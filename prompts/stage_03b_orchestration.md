# 任务：SheFitOps 阶段 3B — 主 Agent DAG 调度、冲突检测、断点恢复与 HITL

请确认阶段 3A 已验收通过，并先阅读 `AGENTS.md`、`docs/DATA_CONTRACTS.md` 第 4/6 节及 `docs/SCHEMA.sql` 的 `task_plans`/`task_steps`/`publish_tasks`/`experience_drafts` 定义。

## 本阶段目标
实现完整的主 Agent 调度图、真并行扇出扇入、跨产物冲突检测、异常暂停与 `PostgresSaver` 断点恢复、`action_hash` 审批幂等与经验回写。

## 需要完成的具体工作
1. **统一调度图（`backend/app/agents/orchestrator.py`）**：
   - 使用 LangGraph `StateGraph` + `PostgresSaver`（按 `thread_id` 持久化）。
   - 支持两种模式：
     - `new_launch`：`01 选品 → (02 Listing // 03 素材 并行扇出) → 汇总/交叉预检 → 04 广告 → 最终汇总验收 → HITL 挂起`
     - `patrol_partial`：按目标痛点仅激活受影响子图（其余节点标 `SKIPPED`）。
   - 每一步开始/结束同步更新 `task_steps`（依赖、输入引用、工具记录、`first_attempt_json`、`output_json`、耗时、Token 成本）及 `task_plans` 汇总成本。
2. **跨产物冲突检测器（`backend/app/agents/conflict_checker.py`）**：
   - 严格实现 `docs/DATA_CONTRACTS.md` 第 6 节全部 5 条规则：`FIT_STANCE_CONFLICT`、`INVENTORY_VS_ADS_CONFLICT`、`HIGH_RETURN_VS_SCALE_CONFLICT`、`EVIDENCE_CLAIM_CONFLICT`、`COMPLIANCE_BLOCK_HIT`。
   - 检出冲突后写入 `task_plans.conflict_report_json`，定向回退涉事节点重写（计入重试上限）。
3. **依赖暂停与断点恢复**：
   - 任一前置节点状态变为 `FAILED` 或 `NEEDS_HUMAN` 时，将所有下游依赖节点置为 `PAUSED_BY_DEPENDENCY`，**立即停止执行下游，避免空跑烧 Token**。
   - 实现 `resume_plan(plan_id, override_patch)`：支持管理员修正输入、草稿或更新规则后，从失败节点原位恢复执行并**复用已 `SUCCEEDED` 的上游节点产物**（不重跑 01 选品等已成功节点）。
4. **HITL 审批与适配器发布（`backend/app/harness/approval_service.py` + `adapters/publisher.py`）**：
   - 验收通过后计算 `action_hash`，创建 `publish_tasks`（`PENDING_CONFIRM`，默认 72h 过期）。
   - 实现 `PublisherAdapter` 抽象接口与 `LocalCatalogMockAdapter`（原子更新 `products.current_listing_json` 并递增 `listing_version`）。
   - 确认接口严格执行：`admin` 校验 → 店铺隔离校验 → 状态与过期校验 → `expected_action_hash` 与当前重算哈希双校验 → 原子条件更新 `UPDATE publish_tasks SET status='APPROVED' ... WHERE id=:id AND status='PENDING_CONFIRM'` → 写入 `audit_logs`。任一漂移或并发抢占返回 `409 Conflict` 及准确错误码。
   - 驳回接口支持勾选写入 `experience_drafts`；新增管理员“晋升经验”接口（写入 `kb_documents` 或规则草稿）。
5. **暴露 REST 接口**：
   - `POST /api/agent/plans`、`GET /api/agent/plans`、`GET /api/agent/plans/{plan_id}`、`POST /api/agent/plans/{plan_id}/resume`
   - `GET /api/approvals`、`GET /api/approvals/{id}`、`POST /api/approvals/{id}/approve`、`POST /api/approvals/{id}/reject`
   - `GET /api/experiences`、`POST /api/experiences/{id}/promote`
6. **集成测试（`backend/tests/test_orchestration_and_hitl.py`）**：
   - 覆盖：`02//03` 并行完成并扇入、冲突检测拦截 `size_up` vs `true_to_size`、缺码拦截 `scale`、上游失败暂停下游、断点恢复不重跑已成功上游、连点/并发确认仅一次成功且第二次 `409`、审批期间改合规规则触发 `RULE_VERSION_DRIFT`、`operator` 越权审批 `403`、驳回沉淀经验并晋升入知识库。

## 硬验收标准
- 上述全部场景均有自动化测试并全绿
- `ruff check backend` 与 `pytest backend/tests` 全绿
