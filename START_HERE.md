# SheFitOps 开工使用指南

本压缩包是 **SheFitOps（欧美跨境女装品牌站 AI 运营闭环工作台）** 的完整开发启动包，目标架构锁定为三层骨架：
**01 数据层 → 02 Harness 层 → 03 Agent 层**。

## 一、压缩包内有什么

```text
shefitops-starter-pack/
├── START_HERE.md                          # 本说明（你先看）
├── AGENTS.md                              # 仓库根目录工程总契约（给 Antigravity / Codex 读）
├── .env.example                           # 环境变量模板（复制到 .env 并填真实 Key，勿提交 Git）
├── .gitignore                             # Git 忽略清单
├── .gitattributes                         # 强制 LF 换行（避开 Windows→Linux Docker 脚本坑）
├── docker-compose.yml                     # 阶段 0 参考编排（PostgreSQL 16 + pgvector + api）
├── docs/
│   ├── PRD.md                             # 完整产品需求文档（v2.0 三层骨架版，无工期压缩）
│   ├── ROADMAP.md                         # 阶段 0 → 5B 路线图与每阶段验收门禁（DoD）
│   ├── DATA_CONTRACTS.md                  # 字段/枚举/错误码/口径公式/action_hash/冲突规则契约
│   ├── SCHEMA.sql                         # PostgreSQL 16 + pgvector 完整建表与指标视图 SQL
│   └── DATASET_GUIDE.md                   # 公开数据集切片来源、筛选规则与合规口径说明
├── skills/                                # 5 份标准 SKILL.md（可直接放入仓库运行）
│   ├── product_research/SKILL.md
│   ├── inventory_alert/SKILL.md
│   ├── listing_optimize/SKILL.md
│   ├── creative_pack/SKILL.md
│   └── ads_diagnosis/SKILL.md
├── data/seeds/                            # 种子配置与示范知识卡
│   ├── stores_seed.json
│   ├── pain_point_taxonomy.json
│   ├── compliance_rules_seed.json         # 28 条基于欧美平台公开条款整理的规则
│   └── kb_docs/                           # 13 篇高密度女装业务/尺码/合规/复盘知识卡
├── evals/
│   └── golden_set_starter.jsonl           # 12 条典型评测样本（阶段 4 扩充到 25–30+ 条）
└── prompts/                               # 按阶段直接发给 Google Antigravity 的任务书
    ├── stage_00_bootstrap.md
    ├── stage_01_data_layer.md
    ├── stage_02_harness_layer.md
    ├── stage_03a_single_agents.md
    ├── stage_03b_orchestration.md
    ├── stage_04_ui_patrol_eval.md
    ├── stage_05_deploy_and_extend.md
    └── codex_review_checklist.md          # 关键节点给 Codex 做只读 Code Review 的模板
```

## 二、标准开工 4 步（Windows 本地 + Docker Desktop）

1. **建项目目录并解压**：新建空文件夹 `shefitops/`，把本压缩包内全部内容解压进去（确保 `AGENTS.md` 在仓库根目录）。
2. **初始化 Git 与环境变量**：
   ```powershell
   git init
   Copy-Item .env.example .env
   # 编辑 .env，填入你的 LLM / Embedding API Key 与强随机 JWT_SECRET
   # 先做一次初始提交作为基线
   git add .
   git commit -m "chore: bootstrap shefitops contracts, schema, skills, and prompts"
   ```
3. **打开 Google Antigravity，一次只发一个阶段**：
   - 第 1 轮对话直接粘贴 `prompts/stage_00_bootstrap.md` 全文（它会自动阅读根目录 `AGENTS.md` 和 `docs/` 契约）。
   - **切记不要一次性把 0→5 全部丢进去**：每完成一个阶段，按 `docs/ROADMAP.md` 的 DoD 亲自跑命令验收通过后，再 `git commit` + 打 Tag（如 `git tag v0.1-foundation`），再进入下一阶段。
4. **关键阶段插入 Codex 只读审查**：
   - 在阶段 1（ETL 去重与口径 SQL）、阶段 2（RBAC/店铺隔离/`action_hash`/BM25 降级）、阶段 3B（并发幂等/冲突检测/依赖暂停/断点恢复）、阶段 5A（部署回滚脚本与安全基线）完成后，把 `prompts/codex_review_checklist.md` 中对应段落发给 Codex 做只读审查，修完 High/Medium 问题再进下一阶段。

## 三、你需要额外准备的 3 样东西（压缩包不包含隐私/密钥）

1. **可用的 LLM API Key（OpenAI 兼容格式）**：填入 `.env` 的 `LLM_API_KEY` 与 `LLM_BASE_URL`（如 DeepSeek 兼容接口）。
2. **可选的 Embedding API Key**：填入 `EMBEDDING_API_KEY` / `EMBEDDING_BASE_URL` / `EMBEDDING_MODEL`（默认按 1024 维 `BAAI/bge-m3` 建模）。暂未配置也没关系，系统按契约会在超时或未配置时**自动降级为纯 BM25 检索并记录告警日志**。
3. **真实评论切片文件**（在阶段 1 使用）：按 `docs/DATASET_GUIDE.md` 从 Hugging Face 镜像下载 `Women's E-Commerce Clothing Reviews` CSV（以及可选的 `Amazon Reviews 2023` 塑身衣原始 JSONL 小切片）放到 `data/raw/`；下载较慢时按指南使用兜底模式，不会阻塞开发。
