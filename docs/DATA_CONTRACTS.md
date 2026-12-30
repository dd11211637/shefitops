# SheFitOps 数据与接口核心契约

所有模块（ETL、Harness 工具、Agent 节点、前端、评测脚本）必须严格对齐本文档。

## 1. 核心枚举

| 枚举名 | 允许值 | 说明 |
| :--- | :--- | :--- |
| `category` | `jeans`, `intimates`, `swimwear`, `shapewear` | 四大主推女装品类 |
| `platform` | `shopify`, `amazon`, `walmart`, `tiktok_shop` | 销售平台枚举 |
| `ad_platform` | `google_ads`, `meta_ads`, `tiktok_ads`, `amazon_ads` | 广告平台枚举 |
| `signal_source` | `seller_sprite`, `sif`, `x`, `reddit`, `tiktok`, `google_trends`, `amazon_reviews_2023`, `kaggle_womens_reviews` | 公共数据源标识 |
| `data_origin` | `public_slice`, `synthetic_demo`, `live_api` | 透明度角标，禁止混淆 |
| `user_role` | `operator`, `admin` | 最小 RBAC 角色 |
| `rule_severity` | `BLOCK`, `WARN` | `BLOCK` 阻断并触发重写；`WARN` 提示不阻断 |
| `plan_mode` | `new_launch`, `patrol_partial` | 全链路编排 / 巡检局部子图 |
| `step_status` | `PENDING`, `RUNNING`, `RETRYING`, `SUCCEEDED`, `FAILED`, `NEEDS_HUMAN`, `PAUSED_BY_DEPENDENCY`, `SKIPPED` | DAG 节点状态机 |
| `approval_status` | `PENDING_CONFIRM`, `APPROVED`, `REJECTED`, `EXPIRED`, `FAILED_APPLY` | `publish_tasks` 状态机 |
| `doc_type` | `brand`, `product`, `size_chart`, `compliance`, `experience` | Harness 知识库分类 |

## 2. 统一指标口径（单一来源）

严禁在 LLM Prompt 或前端各自手算，统一由 `v_sku_metrics_summary` 与 `metrics_service.py` 计算：

- **`bad_review_rate`（差评率）**：`COUNT(rating <= BAD_REVIEW_MAX_RATING) / NULLIF(COUNT(*), 0)`（默认 `BAD_REVIEW_MAX_RATING = 3`）
- **`pain_share_pct`（痛点提及占比）**：某 `pain_point` 在窗口期低星评论中命中的去重评论数 ÷ 窗口期总有效评论数 × 100（保留 1 位小数）
- **`return_rate`（退货率）**：`SUM(returns) / NULLIF(SUM(orders), 0)`
- **`days_of_supply`（可售天数）**：`stock_qty / NULLIF(avg_daily_units_7d, 0)`（若 `avg_daily_units_7d == 0` 返回 `NULL` 并标记 `no_recent_sales`）
- **`ctr`**：`SUM(clicks) / NULLIF(SUM(impressions), 0)`
- **`cvr`**：`SUM(conversions) / NULLIF(SUM(clicks), 0)`
- **`cpa`**：`SUM(spend_usd) / NULLIF(SUM(conversions), 0)`
- **`roas`**：`SUM(attributed_revenue_usd) / NULLIF(SUM(spend_usd), 0)`

## 3. ETL 清洗与脏数据拒收原因码

写入 `reviews_quarantine` 或 `etl_quarantine` 时 `reject_reason` 仅使用以下规范值：
- `DUPLICATE_HASH`：命中唯一哈希，幂等跳过（记计数；可选抽样入隔离表或仅记录批次统计）
- `MISSING_REQUIRED_FIELD`：缺少 `sku_code`、`store_code` 或关键指标主键
- `UNKNOWN_SKU`：`sku_code` 未在 `products` 注册
- `EMPTY_OR_NOISY_TEXT`：正文为空、纯标点符号、或长度 < 3
- `INVALID_RATING`：评分非 `1..5` 整数
- `NEGATIVE_METRIC`：订单数、库存、花费、曝光、点击或收入为负数
- `ENCODING_CORRUPTION`：替换字符 `\ufffd` 或控制字符占比 > 10%
- `INVALID_DATE`：日期无法解析为有效 UTC 时间戳

幂等哈希规则：
- 评论哈希：`SHA-256(f"{sku_code}|{normalized_body_lower}|{source_review_id or 'anon'}")`
- 事实日表幂等键：
  - `sales_daily_facts`: `UNIQUE (store_id, sku_id, fact_date)`
  - `ads_daily_facts`: `UNIQUE (store_id, sku_id, ad_platform, campaign_id, fact_date)`

## 4. `action_hash` 防篡改规范

```python
import hashlib, json

def compute_action_hash(
    sku_code: str,
    store_code: str,
    base_listing_version: int,
    active_rule_version: int,
    skill_versions: dict[str, str],
    target_channel: str,
    proposed_payload: dict,
) -> str:
    canonical_obj = {
        "sku_code": sku_code,
        "store_code": store_code,
        "base_listing_version": base_listing_version,
        "active_rule_version": active_rule_version,
        "skill_versions": dict(sorted(skill_versions.items())),
        "target_channel": target_channel,
        "proposed_payload": proposed_payload,
    }
    raw = json.dumps(canonical_obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
```

审批确认必须同时核对：
1. `request.expected_action_hash == task.action_hash`
2. 基于数据库**当前最新** `products.listing_version`、`system_meta.active_rule_version` 与 `skills_registry` 启用版本重算的哈希 `== task.action_hash`
3. 任一不一致返回 HTTP `409` 与对应错误码（`HASH_MISMATCH` / `RULE_VERSION_DRIFT` / `LISTING_VERSION_DRIFT` / `SKILL_VERSION_DRIFT`）

## 5. 四个子 Agent 输出契约要点

1. **`OpportunityReport`（01 选品）**
   - 必填：`sku_code`, `window_days`, `sample_count`, `insufficient_evidence` (bool), `bad_review_rate_pct` (nullable when insufficient), `top_pain_points[]` (`pain_point`, `count`, `share_pct`, `evidence_review_ids[]`, `sample_quotes[]`), `market_signals_summary[]` (`source`, `signal_id`, `insight`), `inventory_risk_level` (`low`/`medium`/`high`/`stockout`), `fit_guidance_hint` (`size_up`/`true_to_size`/`size_down`/`unknown`), `data_origin_note`
2. **`ListingDraft`（02 Listing）**
   - 必填：`title` (≤ 200 chars), `bullets` (3–5 items, each ≤ 250 chars), `size_faq` (≥ 1 item), `seo_keywords` (5–15 items), `fit_stance` (`size_up`/`true_to_size`/`size_down`/`unspecified`), `cited_review_ids[]`, `claimed_percentages[]` (若有数值宣称则必填以便核验)
3. **`CreativePack`（03 素材）**
   - 必填：`ad_headline_a` (≤ 80 chars), `ad_headline_b` (≤ 80 chars), `tiktok_script` (`hook_3s`, `scenes[]` with `sec`/`visual`/`voiceover`, `cta`), `fit_stance` (`size_up`/`true_to_size`/`size_down`/`unspecified`), `main_image_prompt` (`subject`, `lighting`, `callout_badges[]`, `negative_prompt`)
4. **`AdsPlan`（04 广告）**
   - 必填：`recommendation` (`scale`/`test_cautious`/`hold`/`pause`), `daily_budget_usd` (≥ 0), `channel_allocations[]` (`ad_platform`, `share_pct`, `objective`; 若 `recommendation != 'pause'`，则 `share_pct` 求和必须在 `99.9..100.1` 区间), `stop_loss_rules[]`, `cited_metrics` (`roas`, `return_rate_pct`, `days_of_supply`), `rationale_zh`

## 6. 跨产物冲突检测规则（主 Agent 汇总验收）

| 冲突码 | 触发条件 | 默认处置 |
| :--- | :--- | :--- |
| `FIT_STANCE_CONFLICT` | `02.fit_stance != 03.fit_stance` 且两者均非 `unspecified`（例如 Listing 建议 `size_up` 而视频脚本称 `true_to_size`） | 阻断合并，将 `02`/`03` 不一致节点携冲突提示定向重写（计入重试上限） |
| `INVENTORY_VS_ADS_CONFLICT` | `01.inventory_risk_level in ('high', 'stockout')` 且 `04.recommendation == 'scale'` | 阻断合并，回退 `04` 重写为 `hold` 或 `pause` |
| `HIGH_RETURN_VS_SCALE_CONFLICT` | 窗口退货率 ≥ 25% 或差评率 ≥ 35%，且 `04.recommendation == 'scale'` | 阻断合并，回退 `04` 降为保守测试或暂缓 |
| `EVIDENCE_CLAIM_CONFLICT` | `01.insufficient_evidence == true`，但 `02`/`03` 出现了具体百分比统计断言 | 阻断并重写，移除缺乏样本支撑的百分比断言 |
| `COMPLIANCE_BLOCK_HIT` | 任意英文文案命中 `compliance_rules` 中 `severity='BLOCK'` 规则 | 阻断并携命中规则名与替代建议定向重写 |

## 7. 受控白名单经营问数模板（禁止自由 SQL）

| `template_key` | 允许参数（Pydantic 强校验） | 说明 |
| :--- | :--- | :--- |
| `top_pain_categories` | `window_days: int (7..90)`, `limit: int (1..10)` | 查询授权店铺内各品类低星痛点排行 |
| `sku_bad_review_ranking` | `category: Optional[Category]`, `window_days: int (7..90)`, `limit: int (1..20)` | 按差评率排行 SKU，返回库存与 ROAS |
| `sku_daily_trend` | `sku_code: str`, `window_days: int (7..90)` | 查询单 SKU 每日评论数、差评数、退货数与广告花费趋势 |

## 8. 统一业务错误码

- `400 INVALID_REQUEST` / `UNSUPPORTED_QUERY_TEMPLATE`
- `401 UNAUTHORIZED`
- `403 FORBIDDEN_ROLE` / `FORBIDDEN_STORE_SCOPE`
- `404 RESOURCE_NOT_FOUND`
- `409 HASH_MISMATCH` / `RULE_VERSION_DRIFT` / `LISTING_VERSION_DRIFT` / `SKILL_VERSION_DRIFT` / `INVALID_STATE_TRANSITION`
- `429 RATE_LIMITED`
- `503 LLM_UNAVAILABLE` / `DB_NOT_READY`
