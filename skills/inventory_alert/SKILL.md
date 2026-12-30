---
skill_key: inventory_alert
name: 库存水位预警与缺码判定
version: "1.0.0"
owner_agent: shared
required_tools:
  - get_sku_inventory
output_schema: InventoryRiskAssessment
enabled: true
---

# 库存预警 Skill（inventory_alert）

## 判定口径
基于 `v_sku_metrics_summary.days_of_supply` 与 `products.size_stock_json` 判定：
- `stockout`：总库存为 `0`，或主推核心尺码（如 S/M/L）中 ≥ 2 个码为 `0`。
- `high`：可售天数 `< 14` 天，或核心尺码单码库存 `< 10` 件且近 7 天退货率偏高。
- `medium`：可售天数 `14..28` 天。
- `low`：可售天数 `> 28` 天且无核心码断货。
- 若近 7 天销量为 `0`（`days_of_supply` 为空），按静态库存量标注 `no_recent_sales` 并建议保守观察。

## 联动规则
- 若判定为 `high` 或 `stockout`：
  1. 选品/巡检报告需列出断码明细与补货提醒。
  2. 下游 `ads_diagnosis` Agent 严禁建议扩大预算（`scale`），否则触发 `INVENTORY_VS_ADS_CONFLICT`。
