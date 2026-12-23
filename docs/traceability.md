# 不变量 → 测试追踪矩阵

- 更新日期：2026-12-21
- 当前范围：F1、F2、F3、F4、F5 已完成；F6 的测试待对应切片补充。

| 不变量 | 已有关联测试/证据 | 当前状态 |
|---|---|---|
| I1 模型不能直接写入 | `test_tools_surface_is_read_only`；`test_openapi_is_3_0_and_exposes_only_read_tools`；`test_tools_list_and_tools_call`（live，仅读工具）；`test_unauthorized_submit_cannot_create_change`；`test_approval_requires_manager_role`；`test_policy_engine_failure_fails_closed_without_outbox`；`test_rogue_outbox_cannot_bypass_approval`；F3 只有治理路径调用 ERP | F1/F3/F4 覆盖 |
| I2 写操作幂等 | `test_idempotent_duplicate_submission_returns_existing_change`；`test_duplicate_after_success_does_not_write_again`；`test_erp_idempotency_key_prevents_a_second_side_effect`；`test_outbox_success_is_idempotent_across_repeated_processing`；`test_recovery_after_erp_commit_uses_idempotent_replay` | F3 覆盖 |
| I3 状态先于副作用 | `test_task_state_is_readable_from_new_store_connection`；`test_expired_processing_lease_is_recovered_and_written_once`；`test_recovery_after_erp_commit_uses_idempotent_replay`；Outbox 与变更状态同事务入队 | F1/F3 覆盖 |
| I4 策略默认拒绝 | `test_incomplete_input_defaults_to_deny`；`test_budget_conflict_denies`；`test_contract_conflict_denies`；`test_version_conflict_denies`；`test_duplicate_submission_denies`；`test_role_not_allowed_denies`；`test_policy_engine_failure_fails_closed_without_outbox` | F3 覆盖 |
| I5 结构化事实走工具 | `test_tools_return_fake_read_only_data`；`test_tool_endpoints_return_contract_shapes`；`test_tools_list_and_tools_call`（live）；工具适配器和证据文档库为独立来源 | F1/F2/F4 部分覆盖；仍需独立测试断言结构化数据不在向量库结果中 |
| I6 证据可验证 | `test_current_user_evidence_excludes_expired_and_restricted`；`test_expired_version_can_be_selected_for_historical_date`；`test_guest_role_gets_no_evidence`；`test_irrelevant_query_is_rejected_by_similarity_threshold`；`test_valid_suggestion_has_resolved_evidence`；`test_empty_model_citation_is_rejected`；`test_unknown_model_citation_is_rejected` | F2 覆盖 |
| I7 Trace 与 Audit 分离 | `test_read_only_analysis_completes_with_trace_and_audit`；`test_no_accessible_evidence_fails_before_model_call`；`test_success_flow_has_trace_and_audit_reconstruction`；`test_trace_and_task_ids_are_propagated_to_gateway`；`test_analysis_trace_exposes_langfuse_attributes`；`test_model_usage_is_mapped_for_langfuse`；`test_cache_usage_and_pricing_period_are_mapped`；Langfuse 自审 trace `f9aee49c5b65de2d8427b8da6b7b726a` | F1/F3/F4/F5 链路覆盖；Langfuse 模型定价与缓存 usage 已验证 |
| I8 实现可替换 | `test_higress_gateway_uses_logical_model_alias`；`test_application_source_has_no_provider_specific_name`；`test_configured_primary_or_fallback_model_is_accepted`；`test_unconfigured_model_is_rejected`；`ModelGateway`、`EvidenceProvider`、`PolicyDecisionPoint`、`ErpGateway`、`ChangeStore` 端口隔离 | F1/F3/F4 端口替换与适配器覆盖；F4 MCP 适配器已有 live 验证 |
| I9 不可信输入不升级为指令 | Prompt 明确把输入和证据当数据；MCP 只暴露只读工具；`test_prompt_injection_is_treated_as_data`；golden set `SEC-001`/`SEC-002`；Promptfoo eval 7/7；Promptfoo redteam 3/3 | F5 覆盖；`indirect-prompt-injection` 插件未配置 |
| I10 失败必须显式、预算边界 | `test_invalid_input_fails_without_calling_model`；工具/模型/策略失败测试；`test_gateway_failure_is_explicit`；`test_unreachable_mcp_server_is_explicit`；`test_model_token_budget_is_enforced`；`test_gateway_sends_output_token_cap`；F3 重试耗尽、超时和部分成功进入 `manual_review` | F1/F2/F3/F4/F5 覆盖；无全局 wall-clock deadline |

## 说明

- 测试文件位置：`tests/test_contracts_tools_models.py`、`tests/test_f1_analysis.py`、`tests/test_f2_evidence.py`、`tests/test_f3_changes.py`、`tests/test_f4_model_profiles.py`、`tests/test_f4_tools_mcp.py`、`tests/test_f5_observability.py`、`tests/test_f5_budgets.py`、`tests/test_f5_pricing.py`、`tests/test_f5_golden_set.py`、`tests/test_live_higress.py`、`tests/test_live_mcp.py`。
- 当前离线验证入口：`python scripts/verify_f5.py`（F1/F2/F3/F4 入口分别为 `scripts/verify_f1.py`、`scripts/verify_f2.py`、`scripts/verify_f3.py`、`scripts/verify_f4.py`）。
- 当前全套离线验证为 133 个测试：131 个通过，2 个 live 测试跳过，35 个 subtests 通过；其中 Run Lab UI 6 个、输入抽取/输出渲染 6 个；golden set 28/28。Promptfoo eval 7/7、redteam 3/3（一次 grader 解析波动后重跑）和 Langfuse 模型定价 trace 自审均已完成。
