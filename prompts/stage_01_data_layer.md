# 任务：SheFitOps 阶段 1 — 01 数据层（三类数据 + 四步管道）

请确认阶段 0 已验收通过，并先阅读 `AGENTS.md`、`docs/DATA_CONTRACTS.md`、`docs/DATASET_GUIDE.md`、`docs/SCHEMA.sql` 与 `data/seeds/`。

## 本阶段目标
只完成 **01 数据层** 的接入器、清洗隔离管道、种子/模拟数据构建与指标口径查询服务（不写 RAG、Agent 编排或前端）。

## 需要完成的具体工作
1. **统一接入抽象**：
   - `backend/app/data/connectors/base.py`：定义 `BaseDataConnector`（返回标准化记录流与批次元数据）。
   - `backend/app/data/connectors/local_file.py`：支持 CSV / JSON / JSONL 读取。
   - 在 `connectors/external_stubs.py` 预留 `ShopifyConnector` / `AmazonSPConnector` / `MetaAdsConnector` 的接口骨架（未配置真实凭证时抛明确 `NotImplementedError` 或提示仅开放文件导入，禁止伪造线上数据）。
2. **清洗、去重与隔离管道（`backend/app/data/etl.py`）**：
   - 严格实现 `docs/DATA_CONTRACTS.md` 第 3 节的 8 种 `reject_reason` 规范码。
   - 按 `data/seeds/pain_point_taxonomy.json` 在入库时为评论自动打 `pain_tags_json`。
   - 评论哈希幂等去重；`sales_daily_facts` 与 `ads_daily_facts` 按唯一键 `ON CONFLICT DO NOTHING` / 幂等更新。
   - 脏记录写入 `reviews_quarantine` / `etl_quarantine`，同步更新 `etl_batches` 统计与耗时。
3. **数据集抽样与演示种子脚本（`scripts/prepare_data.py` & `scripts/seed_data_layer.py`）**：
   - 支持两种模式：
     - `--reviews-csv <path>`：读取从公开镜像下载的 `Women's E-Commerce Clothing Reviews` CSV（以及可选 `--amazon-shapewear-jsonl <path>`），按 `docs/DATASET_GUIDE.md` 抽样 250–300 条并重映射 `reviewed_at` 至最近 30 天，标记 `data_origin="public_slice"`。
     - `--fallback-synthetic`（若本地暂未放真实切片）：生成高质量英文样本以保证联调不中断，但必须严格标记 `data_origin="synthetic_demo"`。
   - 导入 `data/seeds/stores_seed.json` 和 4 品类共 12–16 个 SKU（务必包含 `SW-SHAPE-001`、`SW-SWIM-001`、`SW-SWIM-002`、`SW-JEANS-001`、`SW-INTIM-001`）。
   - 刻意埋入 `docs/DATASET_GUIDE.md` 定义的剧本 A（`SW-SHAPE-001` 近 7 天 `roll down` 差评突增 + 缺码 + 低 ROAS 广告计划）与剧本 B（`SW-SWIM-002` 仅 3 条评论）。
   - 生成一份含 ~20 条污染记录的 `data/seeds/dirty_batch_sample.csv`（重复、空评、非法评分 0/6、未知 SKU、负花费、乱码），供验收隔离区。
   - 生成近 30 天对齐契约的 `market_signals`、`sales_daily_facts`、`ads_daily_facts`（均标 `synthetic_demo`）。
4. **统一指标口径服务（`backend/app/data/metrics_service.py`）**：
   - 基于 `v_sku_metrics_summary` 与参数化 SQL 提供只读查询：单 SKU 三域联查（评论痛点 → 尺码库存 → 广告 ROAS）。
5. **REST 接口（临时挂载，阶段 2 加鉴权）或内部 CLI 验数**：
   - 暴露 `POST /api/etl/import`、`GET /api/etl/batches`、`GET /api/etl/quarantine`、`GET /api/stores`、`GET /api/products`、`GET /api/products/{sku_id}/overview`、`GET /api/products/{sku_id}/reviews`、`GET /api/market-signals`。
6. **单元测试（`backend/tests/test_etl_and_metrics.py`）**：
   - 测试 20 条脏数据全部正确分类进隔离表；连续导入 2 次新增为 0；`pain_tags_json` 命中正确；指标口径除零安全。

## 硬验收标准
- `python scripts/seed_data_layer.py ...` 连跑 2 次，第 2 次新增业务记录为 0
- `dirty_batch_sample.csv` 跑批后隔离表可查出多种 `reject_reason` 分布
- 查询 `SW-SHAPE-001` 概览可看到差评突增 + 低可售天数/缺码 + 低 ROAS 的三域关联结果
- `ruff check backend` 与 `pytest backend/tests` 全绿
