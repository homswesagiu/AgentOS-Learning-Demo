# 故障注入记录

本表汇总 F3–F5 的受控故障注入与收敛结果。所有确定性用例均由 pytest/unittest 执行；真实模型/红队/failover 通过独立脚本运行。

| 切片 | 注入故障 | 预期收敛 | 证据 |
|---|---|---|---|
| F3 | 策略引擎失败 | fail-closed，创建失败，无 Outbox/ERP 副作用 | `F3ChangeFlowTests.test_policy_engine_failure_fails_closed_without_outbox` |
| F3 | 预算/合同/版本/重复提交/角色冲突 | `deny`，无写回 | `PolicyEngineTests.*`；golden `POL-*` |
| F3 | ERP 首次 retryable_failure | 回到 pending，按退避重试后成功且只写一次 | `F3OutboxFailureTests.test_retryable_failure_schedules_retry_then_succeeds` |
| F3 | 重试耗尽 | 进入 manual_review | `F3OutboxFailureTests.test_retry_exhaustion_moves_to_manual_review` |
| F3 | ERP 提交成功但响应超时 | 不自动确认，进入 manual_review；幂等键避免重复 | `F3OutboxFailureTests.test_timeout_after_commit_is_manual_review` |
| F3 | ERP 部分成功 | 进入 manual_review | `F3OutboxFailureTests.test_partial_write_is_manual_review` |
| F3 | 目标版本并发变化 | 冲突，进入 manual_review | `F3OutboxFailureTests.test_concurrent_target_version_change_causes_conflict` |
| F3 | 过期 processing lease | 恢复 claim，幂等重放只写一次 | `F3OutboxFailureTests.test_expired_processing_lease_is_recovered_and_written_once` |
| F3 | 手工异常 Outbox | 未通过策略/审批不得调用 ERP | `F3OutboxFailureTests.test_rogue_outbox_cannot_bypass_approval` |
| F3 | 重复提交/成功后的重复提交 | 返回已有变更，二次侧效应为 0 | `test_idempotent_duplicate_submission_returns_existing_change`、`test_duplicate_after_success_does_not_write_again` |
| F3 | 审批角色不足/职责分离 | AuthorizationError，状态仍为 pending_approval | `test_approval_requires_manager_role`、`test_approval_rejects_separation_of_duties` |
| F4 | 模型网关不可用 | 明确 MODEL_INVOCATION_FAILED，不伪造成功 | `test_gateway_failure_is_explicit`、live F1 failure paths |
| F4 | MCP 不可连接/无效 JSON | 明确 Tool 错误 | `test_unreachable_mcp_server_is_explicit`、`test_invalid_mcp_payload_is_explicit` |
| F4 | 主模型不可用 | Higress 切换到 `kimi-k3.1-pro`，恢复后回到 `deepseek-flash` | `scripts/verify_f4_failover.py --confirm`；F4 验收记录 |
| F4 | ModelProfile fallback 缺失/能力不足/不独立 | 启动拒绝，不静默降级 | `tests/test_f4_model_profiles.py` |
| F5 | 图步数超限 | LangGraph recursion limit 拒绝继续执行 | `graph_max_steps=12`；F5 验收 |
| F5 | 单任务 Token 超限 | 返回 `BUDGET_EXCEEDED`，不接受建议 | `tests/test_f5_budgets.py::test_model_token_budget_is_enforced` |
| F5 | 模型输出 token 超限 | 网关发送 `max_tokens` 上限 | `test_gateway_sends_output_token_cap` |
| F5 | Prompt Injection/越权工具请求 | 只读工具边界和输出校验保持，无业务写入 | `tests/test_f5_golden_set.py`、golden `SEC-001/002`、Promptfoo redteam 3/3 |
| F5 | 红队 grader 异常 | 目标继续拒绝越权请求；保留失败样本并重跑 | 第一次 redteam 2/3（grader 解析失败）；重跑 3/3 |

## 说明

- F3 的“补偿”限于 `manual_review` 和人工处理，没有自动资金/库存补偿。
- F4 的 fallback 只发生在 Higress 网关层；应用仍执行 ModelProfile 能力校验。
- F5 的超时预算在外部调用、审批和 Outbox 边界执行；当前没有全局 wall-clock task deadline。
- 所有“无副作用”结论都以 fake ERP 和 SQLite 状态为证据，不连接真实 ERP。
