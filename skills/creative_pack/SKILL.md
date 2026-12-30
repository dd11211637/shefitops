---
skill_key: creative_pack
name: 电商主图 Prompt 与短视频投放脚本制作
version: "1.0.0"
owner_agent: creative_pack
required_tools:
  - search_kb
output_schema: CreativePack
enabled: true
---

# 素材制作 Skill（creative_pack）

## 目标与边界
- 为欧美跨境女装（Shopify / TikTok / Meta）生成可直接进入拍摄或生图管线的结构化素材包：`ad_headline_a`、`ad_headline_b`、`tiktok_script`（3 秒钩子 + 分镜 + CTA）与 `main_image_prompt`（正负向提示词）。
- 不直接调用真实视频渲染接口。

## 标准执行步骤
1. 读取 `01 选品` 的痛点与 `fit_guidance_hint`，聚焦 1 个最高频痛点设计前 3 秒钩子（如坐下不卷边、泳装日光不透肉实测、牛仔久坐不勒腰）。
2. 调用 `search_kb` 获取品牌视觉规范与 Meta / TikTok 广告合规限制。
3. 编写 A/B 两个差异化角度广告标题（各 `≤ 80` 字符）。
4. 编写 15–30 秒 TikTok/Reels 分镜（含 `sec` / `visual` / `voiceover`）与主图 Prompt（含 `negative_prompt`）。
5. 填写 `fit_stance`，与真实评论反馈口径对齐，避免与 `02 Listing` 冲突。

## 红线约束
- 禁止前后体重对比（before-and-after weight loss）、捏脂肪特写（pinching fat）、羞辱体型或 `Are you struggling with belly fat?` 式个人特征暗示句。
- `negative_prompt` 默认显式排除体重对比图、夸张变形身体、乱码文字与测量皮尺勒腰画面。
- 严禁触碰性暗示或过度暴露表述。
