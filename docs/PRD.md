# SheFitOps 产品需求文档（PRD v2.0 — 三层骨架版）

| 字段 | 内容 |
| :--- | :--- |
| **产品名称** | SheFitOps — 欧美跨境女装品牌站 AI 运营闭环工作台 |
| **文档版本** | v2.0（按阶段演进，不绑定压缩工期） |
| **适用业务场景** | 欧美跨境女装品牌独立站与多平台运营，主推 `jeans`（牛仔）、`intimates`（内衣）、`swimwear`（泳装）、`shapewear`（塑身衣） |
| **核心骨架** | **01 数据层 → 02 Harness 层 → 03 Agent 层** |

## 1. 背景、痛点与产品目标

### 1.1 业务痛点
1. **数据割裂**：市场热词/社媒痛点（公共源）、店铺订单/库存/退货（销售源）、广告花费/点击/ROAS（营销源）散落不同后台，很难从一条差评快速联动判断“是版型问题、断码问题还是投放烧钱问题”。
2. **高退货与高合规风险**：牛仔（腰臀比、偏码、弹力）、内衣（罩杯换算、肩带支撑）、泳装（透肉、尺码偏小）、塑身衣（卷边、勒痕、异味）退货率敏感；TikTok / Meta 对贴身与塑身品类广告有严格红线（禁止燃脂/减重/永久塑形承诺、身材焦虑对比等）。
3. **单点对话工具无法工程闭环**：缺少结构化契约、确定性数值校验、失败重试、跨产物冲突拦截、写操作人工确认、成本追踪和经验沉淀。

### 1.2 三条核心业务闭环
1. **新品上线全链路闭环**：选定 SKU 与新品目标 → 主 Agent 编排 `01 选品 → (02 Listing // 03 素材 并行) → 04 广告 → 汇总冲突验收` → 人工确认（`action_hash`）后通过适配器发布。
2. **存量巡检与异常告警闭环**：增量数据清洗与脏数据隔离 → 定时巡检发现差评率/痛点突增、缺码或低 ROAS 异常 → 自动唤起受影响的子图生成调整草稿并推入待审批队。
3. **人工复核与经验回写闭环**：管理员驳回或修正草稿、新增禁用词或修改 `SKILL.md` → 写入 `experience_drafts` 经审定晋升至知识库/规则库并递增版本 → 后续任务即时生效。

### 1.3 核心成功指标（验收参考目标，以实测为准）
- **结构化产出质量**：Golden Set 离线对比（`Baseline` 裸调 vs `Harness` 全链路），Schema 合法率目标 ≥ 96%；已收录 `BLOCK` 级禁用词重试后漏检率目标 ≤ 3%；引用 `review_id` 与占比数字核对一致率目标 ≥ 98%。
- **可靠性与安全**：跨产物冲突（如 Listing 说拍大一码、视频说 True to size）确定性检出；重复确认或规则漂移确认返回 `409 Conflict`；跨店铺或越权调用返回 `403 Forbidden`。
- **可观测与成本**：所有 LLM 与节点执行均落库 `task_steps` / `agent_runs`，记录耗时、Token 数、折算 USD 成本、重试次数与校验轨迹。

## 2. 整体三层架构

### 2.1 01 数据层：打通三类业务数据
| 数据域 | 对齐平台 | 核心回答问题 | MVP 数据策略与标识 (`data_origin`) |
| :--- | :--- | :--- | :--- |
| **01 公共数据源** | 卖家精灵、SIF、X、Reddit、TikTok、Google Trends | 市场在发生什么？ | 公开真实女装评论切片（`public_slice`）+ 模拟热词/趋势/竞品流量 JSON（`synthetic_demo`）+ 预留 `ConnectorAdapter` |
| **02 销售平台数据** | Amazon、Walmart、TikTok Shop、Shopify | 生意实际做得怎样？ | `sales_daily_facts`（默认 Shopify US + Amazon US 两店演示，预留 Walmart/TikTok Shop 枚举与 `store_id` 隔离） |
| **03 营销平台数据** | Google Ads、Meta Ads、TikTok Ads、Amazon Ads | 增长投入是否有效？ | `ads_daily_facts`（AdSet/Campaign 级花费、曝光、点击、转化、归因收入与 ROAS） |

**四步统一管道**：统一数据接入（授权/文件适配器） → 清洗与哈希去重（异常进隔离区） → 统一指标口径（SQL 视图/口径服务） → 关联 SKU / 店铺 / 广告（主外键联查）。

### 2.2 02 Harness 层：可复用能力底座
- **三大核心库**：
  1. **知识库（`kb_documents` / `kb_chunks`）**：产品知识、业务规则（品牌规范、尺码换算、售后与平台合规红线）、经验复盘；按块切分，使用 `pgvector` 向量 + BM25 + RRF（`K=30`）混合检索，Embedding 故障自动降级 BM25。
  2. **Skill 库（`skills/*/SKILL.md` + `skills_registry`）**：`product_research`、`inventory_alert`、`listing_optimize`、`creative_pack`、`ads_diagnosis` 五套标准操作规范，版本与 SHA-256 哈希入库。
  3. **数据库与事实服务**：商品主数据、经营事实表、任务记录表与 `compliance_rules`（带 `active_rule_version` 全局版本）。
- **五项运行支撑**：
  1. 工具接入：统一 Python Service，暴露 FastAPI REST、统一调试 CLI（`python -m app.cli`）及可选标准 `FastMCP` 只读工具。
  2. 上下文与记忆：当前任务走 `task_id` 黑板传递结构化产物引用；历史经验走 `experience_drafts` 暂存→审核→晋升。
  3. 执行控制：网络/429 指数退避重试 + 业务校验失败带错定向重写（上限 2 次）+ `PostgresSaver` 断点恢复。
  4. 权限与审核：JWT + `bcrypt`、RBAC（`operator`/`admin`）、`allowed_store_ids` 店铺隔离、最小工具白名单、`action_hash` + 状态机原子更新。
  5. 评测与日志：节点级耗时/成本/追踪日志与 Golden Set 版本回归。

### 2.3 03 Agent 层：主子分工与协作机制
- **主 Agent · 整体调度**：解析目标 → 生成 `task_plans` / `task_steps` DAG → 依赖编排与分派 → 汇总验收与**跨产物冲突检测** → 发起 HITL 挂起。不直接写业务文案，不越权自动发布。
- **01 选品 Agent**：市场信号、评论痛点、竞品价格区间、库存检查；产出 `OpportunityReport`（证据不足时标 `INSUFFICIENT_DATA`）。
- **02 Listing Agent**（与 03 并行）：英文标题、五点、尺码避坑 FAQ 与词表；产出 `ListingDraft`。
- **03 素材 Agent**（与 02 并行）：主图正/负向 Prompt JSON、TikTok/Reels 3 秒钩子与分镜、A/B 广告标题；产出 `CreativePack`。
- **04 广告 Agent**（依赖 01/02/03）：渠道预算分配（占比之和 = 100%）、测试计划、止损条件与历史指标引用；缺码/高退货 SKU 自动限额或建议停投；产出 `AdsPlan`。

**异常监控与处理 4 环**：
1. 持续监控：状态、耗时、Token 成本、校验通过状态。
2. 识别异常：数据缺失、超时/限流、合规违禁与**跨产物结果冲突**。
3. 自动处理：限定次数定向重试；不可恢复时置 `FAILED` / `NEEDS_HUMAN`，将下游依赖置 `PAUSED_BY_DEPENDENCY`。
4. 人工接管与回写：告警 → 查看现场与 Diff → 人工修正参数/规则/草稿 → **从失败节点原位恢复（Resume）** → 经验回写 Harness `experience_drafts`。

## 3. 角色与权限矩阵（RBAC + 店铺隔离）

| 操作 | `operator` | `admin` |
| :--- | :---: | :---: |
| 查看授权店铺内的商品、评论、市场信号、经营与广告指标 | 允许 | 允许 |
| 受控白名单经营问数（按 `allowed_store_ids` 过滤） | 允许 | 允许 |
| 发起单 SKU/新品 Agent 任务、查看本人任务轨迹与失败节点 | 允许 | 允许（全部） |
| 对本人可见且处于 `NEEDS_HUMAN` 的任务提交重试请求 | 允许（受限） | 允许 |
| 查看脏数据隔离区与清洗批次报告 | 允许 | 允许 |
| 审批通过 / 驳回 `PENDING_CONFIRM` 任务 | 禁止（403） | 允许 |
| 驳回后将经验沉淀入 `experience_drafts` / 晋升至知识库或 `SKILL.md` | 禁止（403） | 允许 |
| 增删改合规规则、知识文档与触发重建向量索引 | 禁止（403） | 允许 |
| 启停 Skill 版本、触发离线评测与“模拟异常巡检” | 禁止（403） | 允许 |
| 管理用户账号、角色与 `allowed_store_ids`、查看全局审计日志 | 禁止（403） | 允许 |

## 4. 四页管理后台规划

1. **`/data`（01 数据层）**：三类业务数据概览卡片（带 `data_origin` 角标）、ETL 批次与脏数据隔离区明细、SKU/店铺/广告关联钻取表、受控白名单经营问数抽屉。
2. **`/harness`（02 Harness 层）**：知识库文档编辑与一键重建索引；Skill 库 `SKILL.md` 展示与启停；合规规则表（常驻 `active_rule_version`）；API / CLI / MCP 工具清单。
3. **`/agents`（03 Agent 层）**：业务目标发起台（新品上线全链路 / 存量局部诊断）；DAG 执行流程图（展示并行与依赖暂停态）；节点详情抽屉（入参、工具结果、重试前后 Diff、冲突告警）；从失败节点恢复入口；`action_hash` 审批队列与驳回回写。
4. **`/monitor`（监控、评测与权限）**：状态/耗时/Token 成本/质量 KPI 趋势、巡检告警与异常模拟触发、Golden Set 回归对比（`Baseline` vs `Harness`）、经验复盘暂存晋升池、账号/权限/审计日志。

## 5. 核心 REST API 清单

- 公开接口：`GET /healthz`、`GET /readyz`、`POST /api/auth/login`
- 数据层：
  - `GET /api/stores`、`GET /api/products`、`GET /api/products/{sku_id}/overview`
  - `GET /api/products/{sku_id}/reviews`、`GET /api/market-signals`
  - `POST /api/etl/import`（`admin`）、`GET /api/etl/batches`、`GET /api/etl/quarantine`
  - `POST /api/analytics/ask`（受控白名单问数）
- Harness 层：
  - `GET/POST/PUT /api/kb/documents`、`POST /api/kb/reindex`（写 `admin`）
  - `GET /api/skills`、`PATCH /api/skills/{skill_key}`（写 `admin`）
  - `GET/POST/PUT/DELETE /api/compliance-rules`（写 `admin`，递增 `active_rule_version`）
  - `GET /api/experiences`、`POST /api/experiences/{id}/promote`（`admin`）
- Agent 与审批层：
  - `POST /api/agent/plans`（发起任务，支持 `mode`: `new_launch` / `patrol_partial`）
  - `GET /api/agent/plans`、`GET /api/agent/plans/{plan_id}`（含所有 `task_steps` 轨迹）
  - `POST /api/agent/plans/{plan_id}/resume`（从失败节点恢复）
  - `GET /api/approvals`、`GET /api/approvals/{id}`
  - `POST /api/approvals/{id}/approve`（带 `expected_action_hash`，原子幂等 + 漂移检测）
  - `POST /api/approvals/{id}/reject`（可选同时写入 `experience_drafts`）
- 监控、巡检与系统：
  - `POST /api/patrol/run`（`admin`）、`POST /api/patrol/simulate-spike`（`admin`）、`GET /api/patrol/alerts`
  - `GET /api/analytics/overview`、`GET /api/evals/latest`、`POST /api/evals/run`（`admin`）
  - `GET /api/audit-logs`（`admin`）、`GET/POST/PATCH /api/users`（`admin`）

## 6. 明确不纳入当前范围（Out of Scope）

- 内部 HR / 招聘管理后台模块（以 `operator`/`admin` 账号、审批状态机与审计日志等价覆盖权限与后台建模）。
- 未授权的真实外部写操作（Amazon SP-API / Shopify / 广告后台直写均抽象为 Adapter 接口，默认接 `LocalCatalogMockAdapter`）。
- 真实短视频渲染/剪辑（交付结构化口播钩子、分镜 JSON 与正负向视觉 Prompt）。
- 独立 Milvus / Elasticsearch / 重型微服务拆分 / 多租户 SaaS 计费。
