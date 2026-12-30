---
skill_key: product_research
name: 选品调研与痛点证据分析
version: "1.0.0"
owner_agent: product_research
required_tools:
  - get_market_signals
  - get_sku_pain_points
  - get_sku_inventory
  - search_kb
output_schema: OpportunityReport
enabled: true
---

# 选品调研 Skill（product_research）

## 目标与边界
- 负责基于客观市场信号、真实评论痛点与库存现状输出可复核的 `OpportunityReport`。
- **禁止**在没有工具证据时猜测爆款结论或编造百分比。
- 当窗口期有效评论数 `< 5` 时，必须输出 `insufficient_evidence: true`、`bad_review_rate_pct: null`，并在建议中注明样本不足。

## 标准执行步骤
1. 调用 `get_sku_pain_points(sku_id, window_days)` 拉取评论总量、低星数、痛点频次、占比及原话 `review_id`。
2. 调用 `get_market_signals(category, sku_id)` 获取热词热度、竞品价格区间与 Reddit/TikTok 讨论摘要。
3. 调用 `get_sku_inventory(sku_id)` 判断库存水位与缺码风险（关联 `inventory_alert` 规则阈值）。
4. 调用 `search_kb` 核对该品类的典型尺码与退换痛点背景。
5. 归纳 `fit_guidance_hint`（`size_up` / `true_to_size` / `size_down` / `unknown`），确保与高频差评方向一致，供下游 `02 Listing` 与 `03 素材` 保持口径统一。

## 红线约束
- 每条 `top_pain_points` 必须附带至少 1 个来自节点 1 返回集合的真实 `review_id`。
- 透传 `data_origin` 信息，区分 `public_slice` 与 `synthetic_demo`。
- 不输出最终定价决策或直接执行采购/上架写操作。

## 输出验收清单
- `sample_count`、`bad_review_rate_pct` 与工具返回值一致（误差 ≤ 0.5%）。
- 明确标出 `inventory_risk_level` 与 `fit_guidance_hint`。
- 给出供下游交接的简洁证据摘要。
