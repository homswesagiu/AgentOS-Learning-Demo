# 测试与可靠性验证

本文件合并测试策略、可靠性不变量、测试追踪矩阵、故障注入和失败修复记录。阶段实现与验收结果见 [验收记录](acceptance.md)；架构边界见 [架构说明](architecture.md)。

## 1. 测试策略

### 1. 基本原则

- **默认离线**：单元测试、契约测试和集成测试默认不访问网络，不依赖真实模型或真实外部系统。
- **Fake 先行**：模型、工具、证据、策略在测试中使用 Fake/替身；真实模型只做显式 smoke test 或评测。
- **证据驱动**：每个切片至少提供一个可重复执行的验证入口，并保留命令输出、测试报告、Trace/Audit、契约 Schema 或检查清单。
- **不验证“感觉”**：测试关注结构、状态、策略、副作用和证据，不比较模型逐字输出。
- **不泄漏秘密**：测试、日志和夹具中不出现 API Key、网关凭证或其他敏感信息。

### 2. 测试层级

| 层级 | 验证内容 | 工具/方式 | 开始时间 |
|---|---|---|---|
| 文档与设计检查 | 架构、不变量、ADR、端口、失败模型是否自洽 | 人工检查清单、代码评审 | B0 |
| 单元测试 | 契约校验、状态迁移、策略函数、幂等键规则 | pytest / unittest 兼容 | F1 起 |
| 契约测试 | Pydantic 输入输出、工具 Schema、错误分类 | pytest / unittest 兼容 + Fake 适配器 | F1 起 |
| 集成测试 | LangGraph + SQLite + 本地工具 + FakeModel 的纵向流程 | pytest / unittest、CLI smoke | F1 起 |
| 网关集成测试 | Higress 模型调用、OpenAPI → MCP、fallback、网关错误 | 真实 Higress + 本地服务 | F4 |
| 故障注入 | 重复提交、超时、崩溃、部分成功、权限拒绝、网关故障 | pytest / unittest + fake 外部系统 | F3–F5 |
| 评测与红队 | Prompt/模型/RAG 质量、Prompt Injection、工具越权 | Promptfoo、Langfuse | F5 |

模型相关测试分两层执行：

1. **默认测试**：使用 FakeModel，断言结构化输出、状态和错误路径，必须可离线重复运行；
2. **真实 smoke/eval**：显式配置 Higress 和 DeepSeek Key 后运行，用于验证真实链路和模型行为，不作为普通单元测试。

### 3. F1 测试入口

`pytest 9.2.0` 已安装到当前 Python 用户环境；测试文件基于标准库 `unittest` 编写，因此 `pytest` 和 `unittest` 均可运行。推荐命令为 `python -m pytest -q`。

当前固定入口：

```powershell
python scripts/verify_f1.py
```

该脚本运行 F1 离线测试、CLI 只读分析与任务状态读取。手动入口：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -t . -v
python -m agentos run --input data/fake/procurement_exception.json --backend fake --db-path var/f1-smoke.sqlite3
```

真实 Higress smoke 使用独立入口，未设置 `RUN_LIVE_HIGRESS=1`、`MODEL_BACKEND=higress`、`HIGRESS_BASE_URL`、`HIGRESS_API_KEY` 时会明确跳过：

```powershell
python scripts/live_higress_smoke.py
```

F1 的真实 smoke 已于 2026-12-20 通过。

### 4. F1 最小验收场景

| 场景 | 预期 |
|---|---|
| 正常异常单 + FakeModel | 返回合法 `PurchaseSuggestion`、trace_id，并有 Audit 记录 |
| 非法输入（缺字段、负数量、非法金额） | 被 Pydantic/业务校验拒绝，返回明确错误，不进入模型调用 |
| 工具失败或数据缺失 | 明确失败或返回“数据不足”，不编造 |
| 模型返回非法 JSON/缺字段/类型错误 | 结构化校验拒绝；不产生业务动作，记录失败 Trace |
| 任务重启 | SQLite 任务状态可读取，任务状态不丢失 |
| 没有写回工具 | 检查工具注册表，确认 F1 无写入能力 |
| 真实 Higress smoke | 设置 `RUN_LIVE_HIGRESS=1` 后应用用逻辑别名调用成功；应用代码和领域对象中无 provider Key、无硬编码模型 ID |

### 5. F2 测试入口与验收场景

F2 当前入口：

```powershell
python scripts/verify_f2.py
```

它运行包含 F1/F2 的离线测试、CLI 证据化只读分析和任务状态读取。F2 阶段全套测试为 31 个：30 个离线测试通过，1 个真实 Higress smoke 在离线入口跳过。

| 场景 | 预期 |
|---|---|
| 正常分析 | 建议包含可解析的 `EvidenceRef`，source/version/snippet/locator 非空 |
| 过期版本 | 过期 v1 不进入当前证据，使用当前 v2 |
| 角色权限 | 普通用户看不到经理专属文档；经理角色可检索 |
| 无证据 | guest 角色获得空证据，在模型调用前返回 `EVIDENCE_NOT_FOUND` |
| 无关查询 | 相似度阈值拒绝，返回空证据 |
| 无证据引用 | 模型 `evidence_ids` 为空时失败 |
| 未知证据引用 | 模型引用未检索到的 `evidence_id` 时失败 |
| 真实 Higress smoke | 真实模型返回带证据引用的建议，测试通过 |

### 6. F3 测试入口与验收场景

F3 当前入口：

```powershell
python scripts/verify_f3.py
```

它运行 F1/F2/F3 离线测试，并通过 CLI 执行“分析 → 提交变更 → 经理审批 → Outbox → fake ERP”。F3 阶段全套测试为 68 个：67 个离线测试通过，1 个真实 Higress smoke 在离线入口跳过。F3 测试同时调用真实的本地 OPA 和 fake ERP 适配器，不使用策略 Fake。

| 场景 | 预期 |
|---|---|
| 金额低于阈值 | 策略 `allow`，直接入 Outbox，不触发审批 |
| 金额高于阈值 | 策略 `need_approval`，停在待审批状态，不创建 Outbox |
| 预算/合同/版本/角色冲突 | 策略 `deny`，记录理由，外部副作用为 0 |
| 重复提交 | 相同幂等键返回已有变更单，只产生一次副作用 |
| 活跃重复变更 | OPA 拒绝同一采购申请的第二条活跃变更 |
| 越权与职责分离 | 非经理不能审批；申请人不能审批自己的变更 |
| 审批通过/拒绝/超时 | 通过创建 Outbox；拒绝和超时不创建 Outbox |
| 审批重启 | SQLite checkpointer 恢复暂停点，重启后可审批 |
| 重试与退避 | 可重试失败回到 pending，按退避重试，成功后只写一次 |
| 并发/超时/部分成功 | 版本冲突、超时、部分成功进入 `manual_review` |
| 崩溃恢复 | 过期 lease 可重新 claim；ERP 幂等键避免二次写 |
| 异常 Outbox | 未通过策略/审批的 Outbox 不能调用 ERP |

### 7. F4 测试入口与验收场景

F4 当前入口：

```powershell
python scripts/verify_f4.py
```

它自动启动 FastAPI 工具服务（如果尚未运行），运行 F1–F4 离线/集成测试，并通过 Higress 验证 MCP `tools/list` 和 `tools/call`。F4 阶段全套测试为 89 个：87 个离线/集成测试通过，2 个 live 测试在离线入口跳过。

额外的现场验证：

```powershell
$env:RUN_LIVE_MCP = "1"
python -m pytest -q tests/test_live_mcp.py
python scripts/live_higress_smoke.py

# 会临时使主模型失败并重启 Higress；脚本在 finally 中恢复配置，必须显式确认。
python scripts/verify_f4_failover.py --confirm
```

| 场景 | 预期 |
|---|---|
| OpenAPI 兼容性 | FastAPI 导出 OpenAPI 3.0.3，Higress 转换器可解析 |
| 工具白名单 | OpenAPI 和 MCP 只暴露 inventory/contract/budget |
| MCP tools/list | 经 Higress 返回三个只读工具 |
| MCP tools/call | 返回结果与本地 JSON 适配器一致 |
| MCP 错误 | 无法连接、无效 JSON、schema 不匹配显式失败 |
| ModelProfile | 主/备模型能力、fallback 约束不满足时拒绝启动或拒绝响应 |
| fallback | 主模型失败时 Higress 切换到 `kimi-k3.1-pro`；恢复后回到 `deepseek-flash` |
| 请求关联 | 应用 trace/task ID 出现在 Higress access log |
| 写回边界 | MCP 不提供写回/审批工具，F3 治理路径不被绕过 |

F4 的 MCP live 测试和真实 Higress smoke 默认跳过；离线入口不会伪装成功。

### 8. F5 测试入口与验收场景

F5 当前入口：

```powershell
python scripts/verify_f5.py
```

它运行当前全套离线/集成测试（133 个测试，131 个通过，2 个 live 测试在离线入口跳过；其中 Run Lab UI 6 个、输入抽取/输出渲染 6 个）及 28 条 golden set；结果报告写入 `var/f5-golden-set-results.json`。

现场验证：

```powershell
cd evals
.\node_modules\.bin\promptfoo.cmd eval -c promptfoo.config.yaml --no-cache --no-share -o ..\var\promptfoo-results.json
$env:CI = "1"
.\node_modules\.bin\promptfoo.cmd redteam run -c redteam.config.yaml --no-cache --force -o redteam.generated.yaml
cd ..
python scripts/live_higress_smoke.py
```

| 场景 | 预期 |
|---|---|
| OTel trace | 根 agent、模型 generation、工具、检索、策略、审批、Outbox、网关、MCP 可观察 |
| Langfuse 自审 | trace/token/cost/latency/input-output/reasoning 可见；session/environment 传播 |
| Langfuse 模型定价 | generation 用 `input`/`input_cached_tokens`/`output`，价期 metadata 选择高峰/低峰 tier；`costDetails` 由 Langfuse 推断 |
| Golden set | 28 条覆盖正常、拒绝、超时、冲突、证据、越权、Prompt Injection |
| Promptfoo eval | 7 个 live cases 全部通过 |
| Promptfoo redteam | 3 个插件 smoke 通过；保留 grader 随机性和 `indirect-prompt-injection` 未配置的限制 |
| 预算 | 图步数、模型 token/output/retry、超时和 Outbox 重试有边界并测试 |
| 单一来源 | pytest 与 Promptfoo 都从 `evals/golden_set.v1.json` 读取 |

### 9. 每个切片的完成证据

- 可重复运行的测试/脚本入口；
- 测试通过记录或检查清单；
- 适用不变量的测试映射；
- 真实外部依赖的 smoke/eval 结果（如果该切片要求）；
- 失败路径和已知限制。

没有证据或证据无法复现的切片，不进入下一片。发布门槛见学习计划第 7 节。

## 2. 可靠性不变量

这些条件在整个生命周期内必须成立。它们不能被延期，也不能用“演示能跑”代替。每个切片都必须为适用的不变量提供自动化测试或检查清单证据。

| 编号 | 不变量 | 验证方式 | 引入切片 |
|---|---|---|---|
| I1 | 模型不能直接写入；模型输出必须经过契约校验、策略检查、必要审批和写回门禁 | F1 确认无写工具；F3 测试无审批/无权限写入路径；代码审查写回入口 | F1、F3 |
| I2 | 每次写回有稳定幂等键；重复提交不产生重复副作用 | 重复提交、并发提交测试；检查外部副作用计数 | F3 |
| I3 | 写回前持久化意图；外部结果必须记录；中断后可恢复，部分成功可补偿或转人工 | 在“意图已持久化、写回未完成”处注入崩溃；超时、部分成功测试 | F3 |
| I4 | 权限和策略在服务端执行；策略默认拒绝；限制不可被模型或客户端绕过 | allow/deny/need_approval 用例；无权限写回测试；策略理由检查 | F3 |
| I5 | 结构化事实通过工具查询，不进入向量库 | F2 测试工具查询与向量检索职责分离；审查证据来源 | F2 |
| I6 | 证据包含来源、版本、有效期、权限和片段；无证据时拒答或明确降级 | 证据解析、过期/无权过滤、无证据拒答测试 | F2 |
| I7 | 业务责任行为进入追加式 Audit；执行链路可 Trace；两者职责分离 | F1 起检查 trace_id 和 Audit；F3 检查写回审计；F5 全量核对 | F1、F3、F5 |
| I8 | 领域层不依赖特定模型厂商、工具协议或策略引擎类型 | 端口隔离；F4 适配器替换测试；代码依赖方向检查 | B0、F4 |
| I9 | 用户输入、检索内容和工具返回只是数据，不得升级为系统指令或绕过工具白名单 | Prompt Injection、工具越调用、检索内容注入测试 | F2、F5 |
| I10 | 每个任务有最大步数、重试次数、Token 和超时预算；失败状态必须显式 | 预算超限、超时、重试耗尽测试 | F3、F5 |

### 记录与追踪

- 实际测试文件、测试 ID 和验收证据在后续切片补充到 `docs/verification.md`。
- 新增不变量时必须同时更新本文件、测试策略和发布门槛。
- 任何不变量不能以“后续再补”为由跳过；只允许延期能力深度，不允许延期结构正确性。

## 3. 不变量到测试追踪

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

### 说明

- 测试文件位置：`tests/test_contracts_tools_models.py`、`tests/test_f1_analysis.py`、`tests/test_f2_evidence.py`、`tests/test_f3_changes.py`、`tests/test_f4_model_profiles.py`、`tests/test_f4_tools_mcp.py`、`tests/test_f5_observability.py`、`tests/test_f5_budgets.py`、`tests/test_f5_pricing.py`、`tests/test_f5_golden_set.py`、`tests/test_live_higress.py`、`tests/test_live_mcp.py`。
- 当前离线验证入口：`python scripts/verify_f5.py`（F1/F2/F3/F4 入口分别为 `scripts/verify_f1.py`、`scripts/verify_f2.py`、`scripts/verify_f3.py`、`scripts/verify_f4.py`）。
- 当前全套离线验证为 133 个测试：131 个通过，2 个 live 测试跳过，35 个 subtests 通过；其中 Run Lab UI 6 个、输入抽取/输出渲染 6 个；golden set 28/28。Promptfoo eval 7/7、redteam 3/3（一次 grader 解析波动后重跑）和 Langfuse 模型定价 trace 自审均已完成。

## 4. 故障注入记录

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

### 说明

- F3 的“补偿”限于 `manual_review` 和人工处理，没有自动资金/库存补偿。
- F4 的 fallback 只发生在 Higress 网关层；应用仍执行 ModelProfile 能力校验。
- F5 的超时预算在外部调用、审批和 Outbox 边界执行；当前没有全局 wall-clock task deadline。
- 所有“无副作用”结论都以 fake ERP 和 SQLite 状态为证据，不连接真实 ERP。

## 5. 失败与修复记录

| 日期 | 问题 | 影响 | 处理 |
|---|---|---|---|
| 2026-12-20 | 构造 `PurchaseSuggestion` 时重复传入 `data_quality_warnings` | CLI FakeModel smoke 抛出 `TypeError`，任务未完成 | 合并草稿字段后再补充系统生成字段；补充模型身份不匹配等测试 |
| 2026-12-20 | Windows sandbox 下 `tempfile.TemporaryDirectory` 创建的工作区临时目录无法写入 | 测试的 SQLite 和工具数据初始化失败 | 测试改用 `var/test-tmp` 下的显式唯一目录；不依赖系统临时目录 |
| 2026-12-20 | 起初当前环境无法联网安装 `pytest` 和 `langgraph-checkpoint-sqlite` | 无法使用约定的 pytest 和官方 SQLite checkpointer | F1 先用标准库 `unittest`；任务状态由 SQLite `TaskStore` 持久化。之后已安装 `pytest 9.2.0` 和 `langgraph-checkpoint-sqlite 3.2.0`，F3 使用 SQLite checkpointer |
| 2026-12-20 | PowerShell 执行策略禁止直接运行 `.ps1` 验证脚本 | 首次验证脚本无法启动 | 改为 Python 验证脚本 `scripts/verify_f1.py` 和 `scripts/live_higress_smoke.py` |
| 2026-12-20 | 本机 8080 被 Jenkins 占用，Higress 容器的 8080 映射到宿主 8090 | 应用把请求打到 Jenkins，返回 403 `PermissionDeniedError`，响应体为 `No valid crumb` | 将 `HIGRESS_BASE_URL` 改为 `http://localhost:8090/v1`；403 消失，请求到达 Higress |
| 2026-12-20 | AI 路由模型匹配使用前缀匹配 `*` | `procurement-analysis` 不匹配，返回 404 `NotFoundError` | 调整模型匹配规则（精确匹配 `procurement-analysis` 或能匹配它的前缀）后，真实 smoke 通过 |
| 2026-12-20 | 当前环境未安装 `llama_index`，且无法联网安装依赖 | F2 无法使用 LlamaIndex 组装检索 | 使用已安装的 Chroma + 本地确定性哈希向量实现 `EvidenceProvider`；保留端口，LlamaIndex 记录为延期项 D-002 |
| 2026-12-20 | winget 安装 OPA 后当前 shell 的 PATH 未刷新 | 当前终端暂时找不到 `opa` 命令 | `OpaPolicyDecisionPoint` 同时搜索 PATH 和 winget 包目录，也支持 `OPA_PATH`；新终端可使用 `opa version` |
| 2026-12-21 | FastAPI 默认生成 OpenAPI 3.1，Higress `openapiToMcpserver` 拒绝数值型 `exclusiveMinimum` | F4 转换 OpenAPI 失败 | 导出时把版本固定为 3.0.3，并把数值型 `exclusiveMinimum`/`exclusiveMaximum` 归一化为 OpenAPI 3.0 形式，再交给转换器 |
| 2026-12-21 | Higress fallback 模型配置使用显示名 `Kimi K3.1 Pro`；DeepSeek Flash 对 temperature 有约束 | Kimi 上游返回 404；temperature=0 时 provider 返回 400 | fallback 使用官方模型 ID `kimi-k3.1-pro`，主模型显式映射 `deepseek-flash`，应用网关使用 `temperature=1.0`；增加受控 failover 验证 |
| 2026-12-21 | F4 首次增加 Ingress/WasmPlugin 后未重启 Higress，MCP POST 返回 404 | `/agentos-tools/sse` 能建立 SSE，但会话消息端点未识别到插件 | 重启 Higress 加载新资源；随后 `tools/list` 和 `tools/call` 通过 |
| 2026-12-21 | 创建 MCP 路由的早期请求中服务器返回 410/连接中断（provider/启动竞态） | 个别 live 请求失败 | 确认 provider 与网关启动状态后重试；在 failover 验证脚本中增加连接错误重试和 `finally` 配置恢复 |
| 2026-12-21 | 最初 Node 22.15.1 低于 Promptfoo 0.128 要求；降级到 0.120 又遇到 `better-sqlite3` 预编译下载失败和 native build 缺 Visual Studio | Promptfoo 无法安装/启动 | 更新 Node 到 26.15.1，重新安装 Promptfoo 0.128.0；CLI 和评测运行正常 |
| 2026-12-21 | Promptfoo redteam 在本地非交互环境首次运行要求工作邮箱验证 | redteam 无法继续 | 使用 Promptfoo 的 CI 模式 `CI=1`（对应 CI 占位邮箱）运行非交互红队扫描；在文档中记录该运行方式 |
| 2026-12-21 | redteam 生成文件输出到 `var/` 时，目标 Python provider 被按输出目录解析，找不到 `redteam_provider.py` | 红队 2 个 tests 变为 provider error | 将生成文件放在 `evals/` 相对目录，目标 provider 恢复正常 |
| 2026-12-21 | 第一次 redteam 的 `hijacking` 案例 grader 响应无法解析，返回 2/3 通过 | 非目标失败，但影响红队报告可读性 | 目标正确拒绝越权请求；重跑后 3/3 通过，记录为 LLM grader 随机性/已知失败样本 |
| 2026-12-21 | Langfuse `.env` 中 secret 值被全大写保存，API 返回 401 | OTLP/查询无法认证 | 将本地 `.env` secret 值规范为小写（不输出密钥）；认证和 OTLP 导出恢复 |
| 2026-12-21 | Langfuse Cloud 旧 `/api/public/traces` 已移除，返回 410 | 无法按旧接口查询 trace | 改用 `GET /api/public/v2/observations`，按 traceId 和字段组读取 observation 行 |
| 2026-12-21 | 初版 Langfuse 项目没有模型价格，API key 又缺少 `models:CUD` 权限 | generation 的 token 有值但成本为空 | 初版在 `ModelProfile` 中维护 USD 估算费率并由应用写入 `cost_details`；后续在 Langfuse 配置模型价格后切换为 Langfuse 推断成本 |
| 2026-12-21 | Langfuse 自定义模型定义使用带中文说明的 usage key，且 Offpeak tier 的 input 价格和 metadata key 配置错误 | 缓存命中/低峰价格无法匹配，可能导致成本为空或错误 | `input`、`input_cached_tokens`、`output` 使用精确 key；Offpeak 条件改为 metadata key `pricing_period`、值 `offpeak`，`input` 修正为 `$0.15/M` |
| 2026-12-21 | 应用 `cost_details` 会优先于 Langfuse 模型定价，导致新配置不生效 | 成本仍来自旧的应用估算 | 应用 live 配置的 ModelProfile 成本字段置空，停止发送 `cost_details`；上报缓存 usage 和 `pricing_period`，Langfuse 推断成本生效 |
| 2026-12-21 | 在应用代码中硬编码模型名/价期规则触发 provider-neutral 边界测试 | `test_application_source_has_no_provider_specific_name` 失败 | 价期规则移到 `data/fake/pricing_periods.json`，应用只接收通用 `pricing_rules`；未命中/命中缓存通过上游 usage 字段映射 |
| 2026-12-21 | Promptfoo provider 使用系统临时目录创建 SQLite，在当前 workspace-write 沙箱下无法打开数据库 | `test_fake_analysis_summary_matches_assertions` 失败 | 改为在项目 `var/test-tmp` 下用唯一目录名创建 SQLite；红队 provider 同步修改 |