# AGENTS.md — SheFitOps 工程开发契约

你正在协作开发 **SheFitOps（欧美跨境女装品牌站 AI 运营闭环工作台）**，主营四大品类：
`jeans`（牛仔）、`intimates`（内衣）、`swimwear`（泳装）、`shapewear`（塑身衣）。

开始任何阶段的任务前，**先阅读**：
1. `docs/PRD.md`（产品边界与功能需求）
2. `docs/ROADMAP.md`（阶段划分与验收门禁）
3. `docs/DATA_CONTRACTS.md`（字段、枚举、口径、冲突规则、`action_hash`、白名单模板）
4. `docs/SCHEMA.sql`（数据库结构基准）

## 1. 锁定技术栈（未经要求禁止擅自替换）

- **后端**：Python 3.11+、FastAPI、SQLAlchemy 2.0、Alembic、Pydantic v2、APScheduler、pytest、ruff
- **Agent 编排**：LangGraph + `langgraph-checkpoint-postgres`（`PostgresSaver` 持久化检查点）
- **数据库与检索**：单实例 PostgreSQL 16 + `pgvector`（`vector(1024)`）；检索使用向量 + `rank_bm25` + RRF（`K=30`）
- **模型接入**：OpenAI 兼容 SDK（环境变量驱动，禁止在代码中硬编码模型 Key 或私有 URL）
- **前端**：React 18 + Vite + TypeScript + Tailwind CSS + Recharts + Lucide Icons
- **鉴权**：JWT（`HS256`）+ `bcrypt`
- **容器与部署**：Docker + Docker Compose + Nginx（HTTPS 配置）

## 2. 三层架构边界（严禁跨层耦合）

1. **01 数据层（`backend/app/data/`）**
   - 所有外部或文件数据源必须通过 `BaseDataConnector` 接口接入。
   - 清洗失败与非法记录必须写入隔离表（`reviews_quarantine` / `etl_quarantine`），禁止静默丢弃。
   - 经营与评论指标口径（`bad_review_rate`、`return_rate`、`CTR`、`CVR`、`CPA`、`ROAS`）只允许在 SQL 视图或 `metrics_service.py` 计算，禁止在 Agent Prompt 或前端自行估算。
2. **02 Harness 层（`backend/app/harness/` + `skills/`）**
   - 业务 SOP 必须存放在 `skills/<skill_key>/SKILL.md` 并同步注册到 `skills_registry`，禁止把大段业务 SOP 硬编码在 Python 字符串里。
   - 数据库工具仅暴露参数化只读查询；白名单经营问数仅允许映射预定义模板枚举，**严禁执行 LLM 生成的任意 SQL**。
   - 合规规则与知识库更新必须触发版本递增（`system_meta.active_rule_version`）或索引重建。
   - 权限校验（RBAC + `allowed_store_ids` 店铺隔离）必须在后端路由和 Service 层强制执行，不得仅靠前端隐藏按钮。
3. **03 Agent 层（`backend/app/agents/`）**
   - 4 个子 Agent（`product_research`、`listing_optimize`、`creative_pack`、`ads_diagnosis`）只授予各自最小工具集。
   - 所有写操作（发布新版 Listing/素材/投放建议）必须经由 `publish_tasks` 挂起为 `PENDING_CONFIRM`，计算 `action_hash`，经 `admin` 确认且通过防漂移校验与条件 `UPDATE` 后，方可调用 `PublisherAdapter`。
   - 业务校验失败（Schema / 合规 `BLOCK` 词 / 非法 `review_id` / 数字越界 / 跨产物冲突）必须将具体错误原因反馈模型做定向重写，上限 2 次；耗尽后置 `NEEDS_HUMAN` 并暂停下游依赖节点（`PAUSED_BY_DEPENDENCY`），禁止继续空跑下游。

## 3. 安全、数据与代码红线

- **严禁提交 `.env`、API Key、真实客户隐私或大体积原始数据集**（`data/raw/` 仅放本地，已在 `.gitignore`）。
- **严禁拼接 SQL 字符串**；统一使用 SQLAlchemy 参数绑定或 `text(...).bindparams(...)`。
- **严禁编造指标或宣称 mock 数据为真实平台 API**；前端与 API 必须透传 `data_origin` 标识（`public_slice` / `synthetic_demo` / `live_api`）。
- **Windows / Linux 跨平台兼容**：所有 `.py`、`.sh`、`.sql`、`.md` 文件使用 UTF-8 编码与 LF 换行；命令行说明同时照顾 PowerShell 与 Bash。
- **阶段边界纪律**：只实现当前阶段 Prompt 明确要求的模块与测试；若发现上游契约缺口，先在回复中指出并提出最小补丁方案，禁止私自重构跨阶段目录或跳过测试。

## 4. 验证与交付习惯

每次完成开发任务后，必须：
1. 实际运行本阶段要求的 `ruff check`、`pytest` 或 `docker compose` 检查命令，并在回复中贴出真实命令输出摘要。
2. 明确列出：新增/修改文件清单、已完成验收项、仍存在的已知限制或未验证项（如无 API Key 仅跑了 Mock 测试必须明说）。
3. 严禁修改既有测试断言来“凑绿”，严禁吞掉异常并返回假成功。
