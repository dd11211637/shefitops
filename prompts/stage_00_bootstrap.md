# 任务：SheFitOps 阶段 0 — 工程底座与契约锁定

请先完整阅读仓库根目录的 `AGENTS.md`、`docs/PRD.md`、`docs/ROADMAP.md`、`docs/DATA_CONTRACTS.md` 和 `docs/SCHEMA.sql`。

## 本阶段目标
只完成 **阶段 0**（不要提前写 ETL 导入、RAG 逻辑、Agent 编排或前端页面），产出可冷启动、可迁移、可探活的工程底座。

## 需要完成的具体工作
1. **目录初始化**（按以下结构建立缺失目录和最小 `__init__.py`）：
   - `backend/app/core/`（config.py, logging.py, errors.py, enums.py, security.py 占位）
   - `backend/app/db/`（session.py, models.py）
   - `backend/app/data/`、`backend/app/harness/`、`backend/app/agents/`、`backend/app/api/`
   - `backend/tests/`、`backend/alembic/`
   - `frontend/`（本阶段先放占位说明即可）
   - `scripts/`
2. **依赖与静态检查配置**：
   - `backend/pyproject.toml`（锁定 Python 3.11+，依赖：fastapi, uvicorn[standard], sqlalchemy>=2.0, psycopg[binary], alembic, pgvector, pydantic>=2, pydantic-settings, pyjwt, bcrypt, python-dotenv, httpx, openai, langgraph, langgraph-checkpoint-postgres, rank-bm25, apscheduler, pandas, pytest, ruff）
   - 配置 `ruff` 规则（行宽 100，检查 E/F/I/B/UP）。
3. **ORM 与 Alembic 迁移**：
   - 在 `backend/app/db/models.py` 中用 SQLAlchemy 2.0 建模，字段、枚举 CHECK、UNIQUE、复合索引必须与 `docs/SCHEMA.sql` 严格一致。
   - 初始化 Alembic 并生成首个迁移版本（含 `vector` / `pgcrypto` 扩展和 `v_sku_metrics_summary` 视图创建及 `downgrade` 清理）。
   - 注意避免和 `docker-entrypoint-initdb.d` 冲突：更新 `docker-compose.yml`，以 Alembic 作为唯一表结构迁移权威来源（不要重复建表冲突）。
4. **FastAPI 应用与基础中间件**：
   - `GET /healthz`：返回进程状态与版本。
   - `GET /readyz`：真实执行数据库连通性与 `pgvector` 扩展检测、`system_meta` 可读检查；失败返回 `503 DB_NOT_READY`。
   - 结构化 JSON 日志 + 请求级 `X-Trace-ID` 中间件 + 统一异常处理（返回 `{"error_code", "message", "trace_id"}`）。
5. **容器化**：
   - 编写多阶段 `backend/Dockerfile`（UTF-8、非 root 运行用户、健康检查友好），确保 `docker compose --profile full up -d --build` 可直接跑通。
6. **最小单元测试**：
   - `backend/tests/test_health.py`：验证 `/healthz`、`/readyz` 与错误响应结构（含 `X-Trace-ID`）。

## 硬验收标准（完成后必须实跑并贴输出摘要）
- `docker compose --profile full up -d --build` 成功且容器 healthy
- `alembic upgrade head` → `alembic downgrade base` → `alembic upgrade head` 成功
- `curl http://localhost:8000/healthz` 与 `curl http://localhost:8000/readyz` 均返回 200
- `ruff check backend` 与 `pytest backend/tests` 全绿
