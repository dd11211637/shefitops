# 任务：SheFitOps 阶段 2 — 02 Harness 层（三大库 + 五项运行支撑）

请确认阶段 1 已通过，并先阅读 `AGENTS.md`、`docs/DATA_CONTRACTS.md`、`skills/*/SKILL.md` 和 `data/seeds/`。

## 本阶段目标
只完成 **02 Harness 层** 的知识库混合检索、Skill 注册加载、合规规则版本管理、统一工具/CLI、检查点初始化、RBAC+店铺隔离以及 `action_hash` 原子审批原语（不写 Agent 节点逻辑）。

## 需要完成的具体工作
1. **知识库入库与混合 RAG（`backend/app/harness/kb_service.py`）**：
   - 扫描 `data/seeds/kb_docs/*.md`，解析 YAML frontmatter，按标题/段落切块（~250–400 tokens，保留 `section_path`、`category`、`doc_type`）写入 `kb_documents` / `kb_chunks`。
   - 调用 OpenAI 兼容 Embedding API 生成 `1024` 维向量；当未配置 Key、超时（8s）或 API 异常时，记录 `rag_fallback="bm25_only"` 并**自动降级为纯 BM25 检索**，不抛 500。
   - 混合检索：`pgvector` 余弦 Top-10 + `rank_bm25` Top-10 → RRF（`K=30`）融合返回 Top-5 带 `doc_key`、`chunk_id`、`section_path`、`score`、`content`。
2. **Skill 库注册与加载（`backend/app/harness/skill_loader.py`）**：
   - 扫描 `skills/*/SKILL.md`，解析 YAML frontmatter，计算文件 SHA-256，幂等同步至 `skills_registry`。
   - 提供 `load_skill(skill_key)`（校验 `is_enabled`，返回正文 + version + hash）。
3. **合规规则库与版本原子递增（`backend/app/harness/rules_service.py`）**：
   - 导入 `data/seeds/compliance_rules_seed.json`（28 条规则）。
   - 提供增删改接口；任意规则写操作在同一数据库事务内递增 `system_meta.active_rule_version`。
   - 提供 `scan_compliance(text_or_dict, category, platform)` 确定性扫描器，返回命中 `BLOCK` / `WARN` 列表、规则代码、命中片段与 `suggestion`（注意预编译 regex 并做好异常正则保存校验，防止 ReDoS 或坏正则入库）。
4. **统一只读工具层与受控白名单问数（`backend/app/harness/tools.py` + `backend/app/cli.py`）**：
   - 封装：`get_market_signals`、`get_sku_pain_points`、`get_sku_inventory`、`get_ads_performance`、`search_kb`。
   - 实现 `docs/DATA_CONTRACTS.md` 第 7 节的 3 个白名单问数模板（强参数校验、强制 `allowed_store_ids` 过滤，严禁自由 SQL）。
   - 建立 `python -m app.cli`（如 `list-skills`、`search-kb`、`pain-points`、`scan-compliance`、`seed-harness`）。
5. **运行支撑与安全底座**：
   - `backend/app/harness/llm_client.py`：统一 OpenAI 兼容调用器（超时 25s、429/5xx 指数退避重试 2 次、Token 与费用核算、写 `agent_runs` 日志）。
   - `backend/app/harness/checkpointer.py`：初始化 LangGraph `PostgresSaver` 并验证连接表创建。
   - `backend/app/core/security.py`：JWT（HS256）+ `bcrypt`、`POST /api/auth/login`、`operator`/`admin` RBAC 依赖、**`allowed_store_ids` 店铺隔离校验**（将阶段 1 的业务路由全部挂上登录与店铺范围校验！）、审计日志写入助手。
   - `backend/app/harness/approval_hash.py`：严格实现 `docs/DATA_CONTRACTS.md` 第 4 节 `compute_action_hash` 与版本漂移校验纯函数。
   - 补齐种子账号初始化（从 `.env` 读取默认账号密码，禁止写死弱密码进代码）。
6. **暴露 Harness REST 接口**：
   - `GET/POST/PUT /api/kb/documents`、`POST /api/kb/reindex`
   - `GET /api/skills`、`PATCH /api/skills/{skill_key}`
   - `GET/POST/PUT/DELETE /api/compliance-rules`
   - `POST /api/analytics/ask`
   - `GET/POST/PATCH /api/users`、`GET /api/audit-logs`（`admin`）
7. **单元测试（`backend/tests/test_harness.py`）**：
   - 测试变体词正则拦截（`b.u.r.n f.a.t`、`guaranteed 2 sizes smaller`）、合规规则增改触发 `active_rule_version` 递增、Embedding 故障降级 BM25、跨店铺访问与 `operator` 调写接口返回 `403`、`action_hash` 对任意字段/版本漂移敏感、白名单问数拒绝非法参数。

## 硬验收标准
- `python -m app.cli` 可单独跑通全部工具与规则扫描
- 置空 `EMBEDDING_API_KEY` 下检索正常返回 BM25 片段且标记 `rag_fallback="bm25_only"`
- 阶段 1 路由全部受 JWT + 店铺隔离保护
- `ruff check backend` 与 `pytest backend/tests` 全绿
