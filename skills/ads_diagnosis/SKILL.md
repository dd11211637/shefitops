---
skill_key: ads_diagnosis
name: 广告诊断与投放预算规划
version: "1.0.0"
owner_agent: ads_diagnosis
required_tools:
  - get_ads_performance
  - get_sku_inventory
  - search_kb
output_schema: AdsPlan
enabled: true
---

# 广告诊断 Skill（ads_diagnosis）

## 目标与边界
- 结合 `01` 痛点/库存、`02` Listing 关键词、`03` 素材包及 `ads_daily_facts` 历史表现，制定保守可验证的渠道投放与止损方案。
- 不直接调用外部广告平台写接口调整出价或预算。

## 决策阈值规则
1. 先检查 `inventory_risk_level` 与 7 天退货率/差评率：
   - 若缺码或断货（`stockout` / `high`），只能输出 `hold` 或 `pause`，并注明补货恢复条件。
   - 若近 7 天退货率 ≥ 25% 或差评率 ≥ 35%，只能输出 `test_cautious`、`hold` 或 `pause`，禁止 `scale`。
2. 检查历史 `ROAS` 与 `CPA`：
   - `ROAS < 1.2` 且花费超过测试基线：排查落地页/尺码期望差，建议停掉低效计划或限额重测新素材。
   - 无历史投放数据：采用 `test_cautious` 小额 A/B 测试。
3. 当 `recommendation != 'pause'` 时，`channel_allocations` 中各渠道 `share_pct` 总和必须等于 `100%`。

## 输出验收清单
- 必须引用真实 `cited_metrics`（`roas`、`return_rate_pct`、`days_of_supply`）。
- 明确写出至少 2 条量化止损条件（如单日花费/CTR/ROAS 熔断线）。
