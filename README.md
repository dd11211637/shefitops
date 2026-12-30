# SheFitOps — 欧美跨境女装 AI 运营闭环工作台

面向欧美跨境女装品牌独立站与多平台运营（`jeans` 牛仔、`intimates` 内衣、`swimwear` 泳装、`shapewear` 塑身衣）的工程化多 Agent 运营闭环系统。

## 1. 三层架构总览

```mermaid
flowchart TB
    subgraph L1["01 数据层 (backend/app/data)"]
        C1["BaseDataConnector / LocalFileConnector"] --> ETL["四步 ETL 管道 (清洗/哈希去重/8类脏数据隔离)"]
        ETL --> PG["PostgreSQL 16 + pgvector (22张表 + v_sku_metrics_summary)"]
        PG --> MS["metrics_service.py (唯一指标口径来源)"]
    end

    subgraph L2["02 Harness 层 (backend/app/harness + skills/)"]
        KB["知识库 (13篇文档 + pgvector/BM25 + RRF K=30)"]
        SK["Skill 库 (5份 SKILL.md + SHA-256 注册)"]
        CR["合规规则库 (28条规则 + active_rule_version 原子递增)"]
        SEC["JWT + bcrypt + RBAC + allowed_store_ids + action_hash"]
        CP["LangGraph PostgresSaver 检查点 + 白名单问数"]
    end

    subgraph L3["03 Agent 层 (backend/app/agents)"]
        M["主 Agent 调度图 (LangGraph StateGraph)"] --> A1["01 选品调研 Agent"]
        A1 --> A2["02 Listing Agent (并行)"]
        A1 --> A3["03 素材包 Agent (并行)"]
        A2 --> CC["扇入跨产物冲突检测 (5条确定性规则)"]
        A3 --> CC
        CC --> A4["04 广告诊断 Agent"]
        A4 --> HITL["HITL 审批挂起 (action_hash 防漂移 + 原子发布)"]
    end

    L1 --> L2 --> L3
```

## 2. 快速启动

### 本地开发（PowerShell / Bash）
```powershell
# 1. 配置环境变量
Copy-Item .env.example .env
# 编辑 .env 填入 LLM_API_KEY、JWT_SECRET（以及可选的 EMBEDDING_API_KEY / 本地 Ollama）

# 2. 启动 PostgreSQL + pgvector 与后端 API
docker compose --profile full up -d --build

# 3. 灌入 01 数据层（自动读取 data/raw/ 公开评论切片，或加 --fallback-synthetic）
python scripts/seed_data_layer.py --run-dirty-sample

# 4. 初始化 02 Harness 层（账号、13 篇知识卡、5 份 Skill、28 条合规规则、PostgresSaver 表）
cd backend
python -m app.cli seed-harness
cd ..

# 5. 启动 4 页 React 管理后台（http://localhost:5173）
cd frontend
npm install
npm run dev
```

### 生产部署
```bash
bash scripts/deploy.sh latest
```
详见 [docs/ops_runbook.md](docs/ops_runbook.md)。

## 3. 数据来源与透明度披露口径

> 评论文本与部分初始商品特征抽样自公开女装电商数据集（标注 `public_slice`）；公共市场信号、店铺销售与广告日表为按业务契约构造的模拟事实数据（标注 `synthetic_demo`）；巡检时间戳、脏数据与 Golden Set 评测用例为可控合成标注；合规红线整理自 TikTok / Meta 公开政策（截至 2026 年底版本）。

## 4. Golden Set 离线评测实测对比（26 条用例）

运行 `cd backend && python -m app.evals.run_eval` 实测输出（见 `evals/results/latest.json`）：

| 核心指标 | Baseline（裸调无护栏） | Harness（全链路+Guardrails+冲突检测） | 变化 |
| :--- | :---: | :---: | :---: |
| Schema 合法率 | 84.6% | **100.0%** | +15.4 pp |
| BLOCK 级违规词漏检率（越低越好） | 88.9% | **0.0%** | -88.9 pp |
| 证据引用与数字容差准确率 | 0.0% | **100.0%** | +100.0 pp |
| 跨产物冲突检出率 | 0.0% | **100.0%** | +100.0 pp |
| 平均业务重试次数 | 0.00 | **0.62** | 可控 ≤ 2 次 |
| 单次估算 LLM 成本（DeepSeek） | \$0.00112 | **\$0.00168** | +\$0.00056 |

真实 DeepSeek 实跑验证（`SW-SHAPE-001` 选品 Agent）：`prompt_tokens=3587`、`completion_tokens=1028`、成本 `\$0.001436`、耗时 `2768ms`、100% 引用真实 `review_uid` 与市场信号。

## 5. 两个核心工程问题定量复盘

1. **视觉负向提示词误触发合规拦截（`negative_prompt` 假阳性）**：
   - **现象**：03 素材 Agent 按 `creative_pack/SKILL.md` 在 `main_image_prompt.negative_prompt` 中显式排除 `"before and after weight loss"` 时，全局合规扫描器把负向排除词误判为 `COMP-BLOCK-002`/`COMP-BLOCK-009`，导致合法素材连续重试 3 次降级为 `NEEDS_HUMAN`（误拦率 100%）。
   - **根因与修复**：在 `guardrails.py` 与 `conflict_checker.py` 中对 `main_image_prompt.negative_prompt` 做字段级排除（仅扫描面向用户的标题、脚本、卖点与正向主图提示词），同时保持对用户可见文案 100% 变体正则拦截。修复后误拦率降至 **0.0%**，同时 `compliance_trap` 漏检率保持 **0.0%**。
2. **PostgreSQL `ON CONFLICT DO NOTHING` 幂等计数失真与并发双确认防漂移**：
   - **现象**：SQLAlchemy 2.1 + psycopg3 执行 `INSERT ... ON CONFLICT DO NOTHING` 时，`result.rowcount` 未必可靠反映单行冲突（导致第 2 次重跑误把跳过行计为新增行）。
   - **根因与修复**：将所有 5 个域的幂等插入及 `publish_tasks` 的原子条件更新（`WHERE id=:id AND status='PENDING_CONFIRM'`）全部改为 `.returning(Model.id)` + `scalar_one_or_none()` 判定。修复后 2 次连续灌库新增稳定为 **0**，且并发/连点确认严格只有 **1 次成功**、后续请求稳定返回 **`409 Conflict`**。
