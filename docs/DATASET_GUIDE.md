# 数据集获取与口径说明指南

本指南服务于 **阶段 1（01 数据层）**。所有真实切片放到 `data/raw/`（已在 `.gitignore`，不提交进仓库）。

## 1. 公开评论与商品数据集来源

### A. 起步切片（最轻、免 Kaggle Key）
- **来源**：Hugging Face 镜像 `chibifire/kaggle-womens-ecom-clothing-reviews`（对应 Kaggle `nicapotato/womens-ecommerce-clothing-reviews`）
- **规模**：23,486 条真实匿名女装评论，含 `Clothing ID`、`Age`、`Title`、`Review Text`、`Rating`、`Recommended IND`、`Positive Feedback Count`、`Division/Department/Class Name`
- **抽样建议**：
  - `Jeans` → 映射为 `jeans`（抽 3–4 个高频 `Clothing ID`，共 ~70 条，高低星兼顾，优先保留含 `waist`, `gap`, `stretch`, `small`, `tight`, `sizing`）
  - `Intimates` → 映射为 `intimates`（抽 3–4 个 `Clothing ID`，共 ~70 条，优先保留含 `cup`, `band`, `strap`, `wire`, `itch`, `fit`）
  - `Swim` → 映射为 `swimwear`（抽 3–4 个 `Clothing ID`，共 ~70 条，优先保留含 `sheer`, `see-through`, `pad`, `coverage`, `ride up`, `small`）
- **局限**：没有时间戳、价格、商品标题五点，也没有独立的 `Shapewear` 类目。

### B. 塑身衣与商品 Meta 补充（可选但推荐）
- **来源**：UCSD McAuley Lab `Amazon Reviews 2023`（Hugging Face `McAuley-Lab/Amazon-Reviews-2023`）
- **注意避坑**：
  - 全量极大，**切勿整包下载**。
  - 在 `datasets >= 4.0` 中已移除加载脚本支持（传 `trust_remote_code=True` 会报错），请**直接下载或流式读取仓库中的原始 JSONL / JSONL.GZ 文件**（先看 `meta_Amazon_Fashion.jsonl.gz` 或 `Clothing_Shoes_and_Jewelry` 子集的前段分块，按标题关键词 `shapewear`、`bodysuit`、`waist trainer`、`tummy control` 过滤）。
- **止损兜底**：如果下载超过 20–25 分钟仍过慢，直接用 A 镜像中 `Intimates` / `Layering` 里匹配 `smooth / tight / compression / bodysuit` 的评论 + 少量合成塑身衣 SKU（在 `source` 和 `data_origin` 明确标 `synthetic_demo`）。

## 2. 三类业务数据如何构造为演示闭环

为了能稳定演示“异常识别、跨产物冲突、巡检告警、广告止损”：
1. **时间重映射**：将抽样评论的 `reviewed_at` 统一重映射到最近 30 天内。
2. **刻意埋设 2 个典型异常剧本**（均标注 `is_synthetic_alert=true` 或 `data_origin='synthetic_demo'`，方便 `reset_demo.py` 清理）：
   - 剧本 A（塑身衣 `SW-SHAPE-001`）：最近 7 天集中出现 `roll down` / `pinch` 差评（差评率 ≥ 40%），同时该 SKU M/L 码库存低于安全水位，且某条 `meta_ads` 计划花费偏高但 ROAS < 1.0 → 触发巡检告警 + 验证 04 广告 Agent 不会盲目建议 `scale`。
   - 剧本 B（泳装 `SW-SWIM-002`）：仅保留 3 条评论（`< 5` 阈值） → 用于验证 `INSUFFICIENT_DATA` 保护，防止编造百分比。
3. **刻意注入 ~20 条脏数据**（放在单独的 `dirty_batch_sample.csv`）：重复行、空正文、非法评分 `0` 与 `6`、未知 SKU、负花费、乱码文本，用于展示 ETL 清洗与隔离区。

## 3. 平台广告合规条款依据（知识库与规则来源）

`data/seeds/compliance_rules_seed.json` 与 `data/seeds/kb_docs/` 整理自以下公开政策页面（截取口径：2026 年底公开版；实际线上投放前应以各平台最新官方政策为准）：
- TikTok Ads 关键词审核规范（`Underwear, swimwear, shapewear` 专项限制）
- TikTok Shop US 健康与体重管理内容规范（禁燃脂/减重/永久/保证效果宣称及变体规避）
- Meta 广告标准（Health & Wellness / Personal Attributes，禁穿戴减重、捏脂肪特写、身材贬低与暗示用户体型特征的句式）

## 4. README 与演示披露口径

对外 README 与面试介绍中统一表述为：
> 评论文本与部分初始商品特征抽样自公开女装电商数据集（标注 `public_slice`）；公共市场信号、店铺销售与广告日表为按业务契约构造的模拟事实数据（标注 `synthetic_demo`）；巡检时间戳、脏数据与 Golden Set 评测用例为可控合成标注；合规红线整理自 TikTok / Meta 公开政策（截至 2026 年底版本）。
