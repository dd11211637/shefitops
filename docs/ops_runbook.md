# SheFitOps 运维与应急手册（Ops Runbook）

## 1. 服务启停

### 本地开发栈
```bash
docker compose --profile full up -d --build
docker compose --profile full ps
docker compose --profile full down
```

### 生产栈（Nginx 反代 + 内网隔离 PG）
```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps
```
> 生产编排 `docker-compose.prod.yml` **不暴露 PostgreSQL `5432` 到公网**，仅允许容器内部网络访问。

## 2. 数据库迁移（Alembic 唯一权威来源）
```bash
cd backend
alembic current
alembic upgrade head
# 紧急回退单步：
alembic downgrade -1
```

## 3. 数据库备份与恢复演练

### 执行压缩备份（默认保留最近 7 份至 `backups/`）
```bash
bash scripts/backup_db.sh
```

### 从备份恢复
```bash
gunzip -c backups/shefitops_<YYYYMMDD_HHMMSS>.sql.gz | \
  docker exec -i shefitops-db psql -U shefitops -d shefitops
```

## 4. 部署与版本回滚
```bash
# 发布新版本（自动备份 -> 构建 -> 迁移 -> 探活 /readyz）
bash scripts/deploy.sh v1.0-release

# 回滚到指定镜像标签
bash scripts/rollback.sh v0.5-app-eval
```

## 5. 默认演示账号与生产安全基线
- 默认种子账号从 `.env` 读取：`SEED_ADMIN_USERNAME`（默认 `admin`）与 `SEED_OPERATOR_USERNAME`（默认 `operator`）。
- **生产上线前必须执行**：
  1. 更换 `POSTGRES_PASSWORD`、`JWT_SECRET`（至少 32 字节强随机）与所有种子账号密码。
  2. 在 `nginx/shefitops.conf` 取消 HTTPS `443` 区块注释并挂载有效 TLS 证书。
  3. 按实际域名收紧 `.env` 的 `CORS_ORIGINS`。

## 6. 常见故障排查
| 症状 | 排查步骤 | 处理方案 |
| :--- | :--- | :--- |
| `/readyz` 返回 `503 DB_NOT_READY` | 检查 `shefitops-db` 日志与 `alembic current` | 确认 `pgvector` 扩展已创建且已执行 `alembic upgrade head` |
| 知识库检索提示 `rag_fallback="bm25_only"` | 检查 `EMBEDDING_API_KEY` 与本地 Ollama/Embedding 服务连通性 | 启动 Ollama 或配置有效 Key 后调 `POST /api/kb/reindex` |
| 审批确认返回 `409 RULE_VERSION_DRIFT` | 审批挂起期间管理员修改了合规规则 | 属预期安全保护：重新跑编排生成基于最新规则的审批单 |
| 演示数据被测试污染 | 需恢复干净演示态 | 运行 `python scripts/reset_demo.py` |
