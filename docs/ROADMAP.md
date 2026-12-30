# SheFitOps 分阶段开发路线图（无压缩版）

原则：**按架构依赖自底向上逐层验收**。上一阶段 DoD 未全部通过前，不进入下一阶段；每阶段验收后执行 `git commit` 与 `git tag`。

## 总览

`阶段 0（底座） → 阶段 1（数据层） → 阶段 2（Harness 层） → 阶段 3A（单 Agent） → 阶段 3B（主子 DAG 与恢复） → 阶段 4（后台/巡检/评测） → 阶段 5A（上线交付） → 阶段 5B（真实生态演进）`

---

## 阶段 0：工程底座与契约锁定（Tag: `v0.1-foundation`）
- **目标**：搭建可启动、可迁移、可观测的单仓骨架。
- **交付**：
  - `backend/`（FastAPI + SQLAlchemy 2.0 + Alembic + Pydantic v2 配置与日志骨架）
  - `backend/Dockerfile`、`docker-compose.yml`（启用 `db` 与 `api`）
  - 基于 `docs/SCHEMA.sql` 对齐的初始 Alembic 迁移（覆盖全部核心表与指标视图）
  - `GET /healthz`、`GET /readyz`（校验 PG 与 `pgvector` 扩展可用）
  - 统一枚举、错误码、请求级 `trace_id` 中间件、`ruff` 与 `pytest` 基础配置
- **验收门禁（DoD）**：
  1. `docker compose --profile full up -d --build` 冷启动无报错
  2. `GET /healthz` 与 `GET /readyz` 均返回 `200`
  3. `alembic upgrade head`、`alembic downgrade base`、`alembic upgrade head` 均成功
  4. `ruff check backend` 与 `pytest backend/tests`（健康探针用例）通过

## 阶段 1：01 数据层——三类业务数据与四步管道（Tag: `v0.2-data`）
- **目标**：真实跑通“统一接入 → 清洗去重与隔离 → 统一口径视图 → SKU/店铺/广告关联”。
- **交付**：
  - `BaseDataConnector` 与 `LocalFileConnector`（CSV/JSON 批量导入，预留外部平台适配器占位）
  - ETL 清洗管道：类目标准化、UTC 时间转换、`SHA-256` 幂等去重、脏数据写入 `reviews_quarantine` / `etl_quarantine`
  - 导入 `data/seeds/` 门店、4 品类 SKU（12–16 个），抽样公开评论（250–300 条）+ 混入 ~20 条脏数据，生成按统一契约对齐的 `market_signals`、`sales_daily_facts`、`ads_daily_facts`（含刻意埋入的 1 组高退货/缺码 + 1 组高花费低 ROAS 计划）
  - 指标口径服务与 `v_sku_metrics_summary` 联查验证
- **验收门禁（DoD）**：
  1. 同一批数据连续导入 2 次，第 2 次新增记录数为 `0`
  2. 隔离区按 `reject_reason` 可查到重复、空评、非法评分、负花费等分类统计
  3. 单条参数化 SQL 可联查某个塑身衣 SKU 的“评论痛点占比 → 尺码库存 → 广告 ROAS”
  4. 所有记录带准确 `data_origin` 角标

## 阶段 2：02 Harness 层——三大库与五项运行支撑（Tag: `v0.3-harness`）
- **目标**：在编写 Agent 逻辑前，完成可独立调用和测试的能力底座与安全护栏。
- **交付**：
  - **知识库**：将 `data/seeds/kb_docs/` 13 篇知识卡入库切块，实现 `pgvector` + `rank_bm25` + RRF（`K=30`）混合检索及 BM25 自动降级
  - **Skill 库**：`SKILL.md` 解析加载器，同步 `skills/` 目录至 `skills_registry`（计算内容哈希与版本号）
  - **合规规则库**：导入 `data/seeds/compliance_rules_seed.json` 28 条规则，实现规则增删改原子递增 `system_meta.active_rule_version`
  - **统一工具层 + CLI**：`get_market_signals`、`get_sku_pain_points`、`get_sku_inventory`、`get_ads_performance`、`search_kb`、以及 3 个受控白名单问数模板；提供 `python -m app.cli` 统一调试入口
  - **运行支撑**：LLM 客户端封装（超时、429/5xx 退避重试、Token 成本核算）、`PostgresSaver` 初始化、JWT + `bcrypt` + RBAC + `allowed_store_ids` 店铺隔离、`action_hash` 与状态机原子确认服务
- **验收门禁（DoD）**：
  1. `python -m app.cli` 可单独跑通全部 5 个只读工具与混合检索
  2. 断开/置空 Embedding Key 时自动降级 BM25 并记录告警，不崩溃
  3. 新增 `BLOCK` 规则后 `active_rule_version` 自动 +1
  4. 越权或跨店铺访问单元测试稳定返回 `403`

## 阶段 3A：03 Agent 层——四个专职子 Agent 独立闭环（Tag: `v0.4a-agents`）
- **目标**：逐个打磨 4 个子 Agent 的输入契约、Skill 注入、结构化产出与 Guardrails 定向重写。
- **交付**：
  - `product_research`、`listing_optimize`、`creative_pack`、`ads_diagnosis` 四个独立子模块
  - 确定性 Guardrails 校验器（Pydantic Schema、字符上限、`BLOCK`/`WARN` 合规词与变体检测、`review_id` 合法性、百分比容差 `±0.5%`、预算求和 `=100%`、样本 `<5` 禁断言）
  - 保留 `first_attempt_payload_json` 与 `validation_history_json`；业务校验失败带具体报错原因定向重写（上限 2 次）
- **验收门禁（DoD）**：
  1. 4 个子 Agent 均可按 SKU 独立运行并返回合法结构化结果或明确 `NEEDS_HUMAN`
  2. 注入违禁功效词（含分隔符变体）或非法 `review_id` 时必被拦截并触发定向重写
  3. 样本 `<5` 的 SKU 稳定产出 `INSUFFICIENT_DATA` 标识，无捏造百分比

## 阶段 3B：03 Agent 层——主子 DAG 编排、冲突检测与断点恢复（Tag: `v0.4b-orchestration`）
- **目标**：把 4 个子 Agent 串联为真正的主 Agent 调度图，跑通异常 4 环与 HITL 回写闭环。
- **交付**：
  - LangGraph 统一调度引擎：支持 `new_launch`（`01 → 02 // 03 → 04 → 汇总`）与 `patrol_partial`（局部子图重跑）
  - 汇总验收与跨产物冲突校验（尺码表述冲突、缺码/高退货 vs 扩量投放冲突、合规漏网拦截）
  - 异常控制：节点失败或硬阻塞时自动将下游置 `PAUSED_BY_DEPENDENCY`；基于 `PostgresSaver` 从失败节点原位 Resume 并复用成功上游产物
  - HITL 审批：`PENDING_CONFIRM`、`action_hash` 双校验（防篡改 + 防规则/Listing 版本漂移）、条件 `UPDATE` 幂等发布（`LocalCatalogMockAdapter`）、驳回写入 `experience_drafts` 与晋升接口
- **验收门禁（DoD）**：
  1. `02` 与 `03` 并发执行轨迹可验证
  2. 至少演示 3 类真实异常（数据缺失、违禁拦截重试、跨产物冲突/依赖暂停与断点恢复）
  3. 重复点击确认或审批期间改规则，确认接口稳定返回 `409 Conflict`

## 阶段 4：业务后台、自动化巡检与评测门禁（Tag: `v0.5-app-eval`）
- **目标**：交付可演示、可监控、可回归的完整产品形态。
- **交付**：
  - 4 页 React 后台：`/data`、`/harness`、`/agents`、`/monitor`
  - `APScheduler` 定时巡检任务（含 24h 冷却去重）与 `simulate-spike` 模拟突增触发接口
  - Golden Set 扩充至 25–30+ 条，完成 `python -m app.evals.run_eval` 对比 `Baseline` vs `Harness` 并渲染到 `/monitor`
  - 完整 `pytest` 单元与集成测试套件、`reset_demo.py` 一键复位演示态脚本
- **验收门禁（DoD）**：
  1. 三条核心业务闭环可纯通过浏览器走完
  2. `ruff check` 与全部 `pytest` 全绿
  3. 评测看板展示真实生成的对比指标与单次成本/延迟

## 阶段 5A：工程上线交付与运维规范（Tag: `v1.0-release`）
- **目标**：具备 Linux 服务器独立部署、监控、备份、回滚与交付文档。
- **交付**：
  - 多阶段 `Dockerfile`、生产版 `docker-compose.prod.yml`、Nginx（HTTPS 配置模板）
  - `scripts/backup_db.sh`、`scripts/deploy.sh`、`scripts/rollback.sh`
  - GitHub Actions CI（lint + test + build check）
  - 完善 `README.md`（架构图、数据口径、评测对比、最难问题定量复盘）与 `docs/ops_runbook.md`
  - 可选加分：`FastMCP` 只读工具 Server（暴露 `get_sku_pain_points` 与 `search_compliance_kb`）、飞书多维表格 CSV/XLSX 导出与 Webhook 通知
- **验收门禁（DoD）**：
  1. 连续 2 次冷启动通过 `/readyz`
  2. 备份→删测试表→还原演练通过；版本回滚演练通过

## 阶段 5B：真实平台生态演进（长期迭代）
- 按只读→可控写顺序逐个替换适配器：公开情报源（Reddit API / Google Trends / 社媒接口）、Shopify Admin API、Amazon SP-API、TikTok Shop、Meta/TikTok/Google Ads（保持审批闸门与单日预算硬上限）。
- 知识库扩大后引入 Reranker 精排；接入 OpenTelemetry / Langfuse；基于真实线上 CTR / CVR / 退货率建立持续回流评测集。
