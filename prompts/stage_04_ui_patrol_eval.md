# 任务：SheFitOps 阶段 4 — 四页业务后台、定时巡检与 Golden Set 评测

请确认阶段 3B 已验收通过，并先阅读 `AGENTS.md`、`docs/PRD.md` 第 4 节及 `evals/golden_set_starter.jsonl`。

## 本阶段目标
交付完整可演示的 React 管理后台、定时巡检闭环、Golden Set 离线对比评测脚本及演示一键复位工具。

## 需要完成的具体工作
1. **定时巡检与异常模拟（`backend/app/patrol/service.py` + APScheduler）**：
   - 按 `.env` 阈值扫描全部在售 SKU（近 7 天评论 ≥ 5 且差评率 ≥ 35%，或单痛点占比 ≥ 30% 且较基线期上升 ≥ 15pp，或 ROAS < 1.2 且有显著花费）。
   - 24h 冷却去重：同一 `sku_id + trigger_key` 冷却期内写 `COOLDOWN_SKIPPED` 不重复建单。
   - 命中时写 `patrol_alerts` 并自动触发 `patrol_partial` 任务推入 `PENDING_CONFIRM`。
   - 提供 `POST /api/patrol/run` 与 `POST /api/patrol/simulate-spike`（向 `SW-SHAPE-001` 写入 6 条带 `is_synthetic_alert=true` 的 `roll down` 差评并同步跑巡检）。
2. **评测集与对比脚本（`evals/golden_set.jsonl` + `backend/app/evals/run_eval.py`）**：
   - 基于 `evals/golden_set_starter.jsonl` 扩充至 **25–30 条**覆盖 4 大品类与全部异常/正常类型的用例。
   - 同时跑 `Baseline`（无 RAG、无校验重写、单次裸调） vs `Harness`（完整工作流 + Guardrails + 定向重试）。
   - 输出 `evals/results/latest.json`（含 Schema 通过率、BLOCK 漏检率、引用/数字准确率、冲突检出率、平均延迟、单次成本、平均重试次数与运行时间戳），通过 `GET /api/evals/latest` 供看板展示。
3. **四页 React + TypeScript + Tailwind 后台（`frontend/`）**：
   - 登录页（JWT + 角色态展示 + 退出）。
   - **`/data`（01 数据层）**：三类数据源概览卡片（带 `public_slice` / `synthetic_demo` / `live_api` 角标）、ETL 批次与脏数据隔离区筛选表、SKU/店铺/广告联查钻取、受控白名单经营问数抽屉（显示命中的模板名、参数与查询表）。
   - **`/harness`（02 Harness 层）**：知识库 Markdown 列表/编辑/新建 + “重建向量索引”（展示 BM25 降级提示）；Skill 库 `SKILL.md` 查看与启停；合规规则增删改（顶部常驻 `active_rule_version`）；API / CLI / 可选 MCP 工具清单。
   - **`/agents`（03 Agent 层）**：发起任务表单（SKU + `new_launch`/`patrol_partial`）→ 用清晰清爽的 CSS Grid/Flex 流程图展示主 Agent → 01 → 02 // 03 → 04 → 汇总状态（含 `PAUSED_BY_DEPENDENCY` 标识）→ 点击节点展开抽屉看工具调用、证据 `review_id`、**重试前后 Diff 高亮对比**、冲突报告、“从失败节点恢复”按钮 → 审批队列 Tab（新旧 Listing Diff、`action_hash` 短摘要、通过/驳回 + 勾选沉淀经验）。
   - **`/monitor`（监控/评测/权限）**：KPI 卡片、Recharts 成本与品类痛点图、巡检告警表与“模拟差评突增并立即巡检”按钮、Golden Set `Baseline vs Harness` 对比图、经验复盘暂存晋升池、账号/角色/`allowed_store_ids` 管理与审计日志（按权限隐藏或禁写，后端同样校验）。
4. **一键复位脚本（`scripts/reset_demo.py`）**：
   - 清理 `is_synthetic_alert=true` 评论、测试生成的任务/审批单/巡检告警/临时规则，恢复演示初始态（`SW-SHAPE-001` 回到标准演示态）。
5. **前后端联调与测试**：
   - `frontend`: `npm run build` 零 TypeScript/Vite 错误。
   - `backend`: 补充巡检冷却去重与模拟突增测试；全套 `pytest` 全绿。

## 硬验收标准
- 三条业务闭环纯通过浏览器无报错走完
- `/data` 清晰标注各来源 `data_origin`
- `/agents` 可清晰演示：重试前违禁拦截 Diff、冲突拦截、暂停与恢复、`action_hash` 审批防漂移
- `npm run build`、`ruff check backend`、`pytest backend/tests` 全绿
