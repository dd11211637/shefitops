# 给 Codex 做只读 Code Review 的专用 Prompt

在阶段 1 / 阶段 2 / 阶段 3B / 阶段 5A 完成后，切到 Codex 开启 **只读审查（不要直接改代码）**，发送以下 Prompt：

```text
请对当前仓库执行严格只读 Code Review，对照 AGENTS.md、docs/DATA_CONTRACTS.md 与 docs/SCHEMA.sql，
重点排查以下 7 类高风险问题，按 Severity (Critical / High / Medium / Low) 输出文件路径、行号、风险场景与最小修复建议：

1. SQL 注入与数据口径绕过：是否存在字符串拼接 SQL、自由 SQL 执行，或在 Agent/前端手算核心指标而非复用视图/指标服务。
2. 权限越权与店铺隔离：是否有写接口遗漏 admin 角色校验，或列表/查询/问数/审批接口遗漏 allowed_store_ids 过滤（IDOR 越权）。
3. 合规 Guardrails 与反幻觉漏洞：regex 是否有坏模式/ReDoS 风险，变体禁用词能否绕过，review_id 与百分比核对是否可被空数组/伪格式绕过，insufficient_evidence 时是否仍允许编造统计断言。
4. 并发幂等与 action_hash 漂移：approve 接口是否同时校验 expected_action_hash + 最新库内 listing_version/active_rule_version/skill_versions？条件 UPDATE 是否防并发双击？异常回滚是否安全？
5. DAG 状态机与断点恢复：前置 FAILED/NEEDS_HUMAN 时下游是否真正暂停（PAUSED_BY_DEPENDENCY）而不是继续调用 LLM？resume 是否可能重复执行已 SUCCEEDED 节点或篡改审计历史？
6. 数据污染与凭据泄漏：是否存在硬编码 API Key/JWT Secret/弱默认密码、未过滤异常日志泄露 token、或把 synthetic_demo 错标为 public_slice/live_api。
7. 容器与运维脚本安全：Dockerfile 是否使用 root、.sh 是否 CRLF 换行、docker-compose.prod.yml 是否暴露数据库端口到公网、backup/deploy/rollback 是否缺少 set -euo pipefail 与健康探活校验。

最后请总结：哪些问题必须在本阶段修完才能进入下一阶段，哪些可留到后续优化。
```
