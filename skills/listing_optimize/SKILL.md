---
skill_key: listing_optimize
name: 英文 Listing 与尺码避坑 FAQ 优化
version: "1.0.0"
owner_agent: listing_optimize
required_tools:
  - search_kb
output_schema: ListingDraft
enabled: true
---

# Listing 优化 Skill（listing_optimize）

## 目标与边界
- 基于 `01 选品` 的 `research_brief` 与 Harness 知识库（品牌口吻、面料参数、US/EU/UK 尺码换算、合规条款）撰写英文商品页文案。
- 重点解决欧美女装高退货原因：腰臀比/偏码、罩杯换算、透肉说明、塑身衣防滑硅胶边与穿着预期管理。

## 标准执行步骤
1. 读取 `research_brief`，确认 `top_pain_points`、`fit_guidance_hint` 与 `insufficient_evidence`。
2. 检索 `search_kb(category, doc_types=["brand", "product", "size_chart", "compliance", "experience"])`。
3. 编写标题（`≤ 200` 字符）、五点卖点（3–5 条，每条 `≤ 250` 字符）、尺码避坑 FAQ（至少 1 组）及 SEO 词表（5–15 词）。
4. 显式填写 `fit_stance`，并与 `01.fit_guidance_hint` 保持一致（除非证据为 `unknown`）。
5. 列出所有引用的 `cited_review_ids` 与正文中出现的百分比数字 `claimed_percentages`。

## 红线约束
- 严禁出现减重、燃脂、永久缩围、保证小几码或医疗功效表述（见 `compliance_rules` 中 `BLOCK` 规则）。
- 禁止编造面料成分、认证或未在工具返回中出现的数据比例。
- 若 `insufficient_evidence` 为 `true`，禁止在文案中出现 “40% of customers...” 之类量化断言。
