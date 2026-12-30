---
doc_key: exp_shapewear_roll_down_001
title: 历史复盘样例：塑身衣文案与视频口径冲突导致退货升高
doc_type: experience
category: shapewear
---

# 经验复盘样例 #001

- **背景异常**：早期某塑身连体衣 SKU 的详情页写有 “Between sizes? Size up”，但配套 TikTok 短视频脚本仍沿用旧模板口播 “True to size, ultra-tight snatch”，导致新客按小码下单后集中反馈卷边与勒痕。
- **处置方案**：
  1. 在主 Agent 汇总验收节点新增确定性冲突规则 `FIT_STANCE_CONFLICT`。
  2. 素材文案禁止使用 `snatch / extreme compression / never rolls`，统一对齐为 `smoothing support + double-line grip trim + size up if between sizes`。
- **复用提示**：后续所有塑身衣上新与改款必须同时检查 `02 Listing` 与 `03 素材` 的 `fit_stance` 一致性。
