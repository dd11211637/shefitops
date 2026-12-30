# 任务：SheFitOps 阶段 5 — 工程上线交付（5A）与可选生态扩展（5B）

请确认阶段 4 已验收通过。

## 5A. 生产部署与运维交付（必做）
1. **生产编排与 Nginx**：
   - `frontend/Dockerfile` 多阶段构建静态产物，由 Nginx 托管前端并反代 `/api/`、`/healthz`、`/readyz` 到后端 `api`。
   - `nginx/shefitops.conf`（包含 gzip、基础安全响应头、请求体大小限制与 HTTPS 证书挂载注释说明）。
   - `docker-compose.prod.yml`（不直接把 PG `5432` 暴露到公网，仅容器内网通信）。
2. **安全加固**：
   - 确认 CORS 白名单来自 `.env`、LLM 触发接口挂载基础频率限制（`RATE_LIMIT_AGENT_RUNS_PER_MIN`）、用户自定义文本做长度校验与基础 Prompt Injection 模式告警记录（如 `ignore previous instructions`、`reveal system prompt`）。
3. **运维脚本（LF 换行，带失败退出 `set -euo pipefail`）**：
   - `scripts/backup_db.sh`：`pg_dump` 压缩输出至 `backups/` 并保留最近 N 份。
   - `scripts/deploy.sh`：拉取/构建镜像、备份、执行 `alembic upgrade head`、启动新容器、轮询 `/readyz` 健康检查。
   - `scripts/rollback.sh`：按传入版本 Tag 回退镜像并做健康探活（提示是否需要恢复备份）。
4. **CI 与完整文档**：
   - `.github/workflows/ci.yml`：push/PR 自动跑 `ruff check`、`pytest`（使用 PG service）与前端 `npm run build`。
   - `README.md`：三层架构图（Mermaid）、快速启动、数据来源与透明度声明、Golden Set 评测前后对比实测表、两个最难解决问题定量复盘。
   - `docs/ops_runbook.md`：启停、迁移、备份/恢复、回滚、常见故障排查、默认账号说明（提醒生产必改密码）。

## 5B. 可选生态扩展（按需逐项解锁）
- **FastMCP 只读工具 Server**（`backend/app/mcp_server.py`）：暴露 `get_sku_pain_points` 与 `search_compliance_kb` 两个只读工具，附 MCP Inspector / 客户端配置样例。
- **飞书多维表格导出 & Webhook 告警**：审批/选品结果导出标准 XLSX/CSV；巡检告警支持可选推送测试群 Webhook。
- **主图概念图生成开关**：受 `ENABLE_IMAGE_GEN` 与 `IMAGE_GEN_DAILY_LIMIT` 控制，失败回退 Prompt JSON。
- **真实平台只读适配器**：按需逐步接入公开社媒/趋势源、Shopify Admin API 或 Amazon SP-API（写操作继续保留审批闸门）。

## 硬验收标准（5A）
- 连续 2 次 `docker compose` 冷启动通过 `/readyz`
- 实际跑通一次 `backup_db.sh` 与恢复演练
- `deploy.sh` / `rollback.sh` 在测试环境或 dry-run 校验语法无误（`bash -n`）
