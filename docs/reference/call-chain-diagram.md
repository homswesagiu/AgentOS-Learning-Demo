# 业务调用链路图

本文用“文件::函数 → 被调用函数”的方式描述业务调用链，并尽量标出：

- 调用方和被调用方；
- 传入参数；
- 返回值；
- 关键副作用；
- 失败分支。

图例：

```text
文件::函数(参数) -> 返回类型
    -> 被调用函数(参数) -> 返回类型
```

说明：这是业务主链路；日志、审计、格式化、异常转换等低层辅助函数只在必要时列出。每个函数的中文 docstring 和字段说明见 [class-and-interface-reference.md](class-and-interface-reference.md)，业务说明见 [architecture.md](../architecture.md)。

## 1. 文件入口索引

| 文件 | 主要职责 |
|---|---|
| [cli.py](../../src/agentos/cli.py) | 命令行入口和子命令 |
| [runtime.py](../../src/agentos/runtime.py) | 分析/变更运行时装配 |
| [application/service.py](../../src/agentos/application/service.py) | 只读分析用例 |
| [application/graph.py](../../src/agentos/application/graph.py) | 只读分析状态图 |
| [application/change_service.py](../../src/agentos/application/change_service.py) | 受治理变更用例 |
| [application/change_graph.py](../../src/agentos/application/change_graph.py) | 策略和审批状态图 |
| [adapters/tools.py](../../src/agentos/adapters/tools.py) | 本地只读工具 |
| [adapters/evidence.py](../../src/agentos/adapters/evidence.py) | Chroma 证据检索 |
| [adapters/models.py](../../src/agentos/adapters/models.py) | 模型网关 |
| [adapters/opa.py](../../src/agentos/adapters/opa.py) | OPA 策略调用 |
| [adapters/fake_erp.py](../../src/agentos/adapters/fake_erp.py) | fake ERP 写回 |
| [adapters/persistence.py](../../src/agentos/adapters/persistence.py) | SQLite 持久化 |
| [adapters/mcp_tools.py](../../src/agentos/adapters/mcp_tools.py) | MCP 工具客户端 |
| [api/tool_service.py](../../src/agentos/api/tool_service.py) | FastAPI 只读工具端点 |
| [adapters/tracing.py](../../src/agentos/adapters/tracing.py) | OTel trace/指标 |
| [api/ui_app.py](../../src/agentos/api/ui_app.py) | Run Lab UI 页面和 JSON API |

## 2. 顶层入口

```text
__main__.py
  -> cli.py::main() -> int
       -> cli.py::build_parser() -> argparse.ArgumentParser
       -> args.func(args) -> int
            ├─ _run_command(args)                  # agentos run
            ├─ _show_command(args)                 # agentos show
            ├─ _submit_change_command(args)        # agentos submit-change
            ├─ _decide_approval_command(args)      # approve-change / reject-change
            ├─ _expire_approvals_command(args)     # expire-approvals
            ├─ _process_outbox_command(args)       # process-outbox
            ├─ _show_change_command(args)          # show-change
            ├─ _list_changes_command(args)         # list-changes
            └─ _serve_tools_command(args)          # serve-tools
```

CLI 子命令和入口函数：

| 命令 | 入口函数 | 主要行为 |
|---|---|---|
| `run` | `cli.py::_run_command` | 调 `build_runtime` 和 `AnalysisService.run` |
| `show` | `cli.py::_show_command` | 直接读 `SQLiteTaskStore` |
| `submit-change` | `cli.py::_submit_change_command` | 校验 `BusinessPatch`，调 `ChangeService.submit_change` |
| `approve-change` / `reject-change` | `cli.py::_decide_approval_command` | 调 `ChangeService.decide_approval` |
| `expire-approvals` | `cli.py::_expire_approvals_command` | 调 `ChangeService.expire_approvals` |
| `process-outbox` | `cli.py::_process_outbox_command` | 调 `ChangeService.process_outbox` |
| `show-change` | `cli.py::_show_change_command` | 直接读 `SQLiteChangeStore` |
| `list-changes` | `cli.py::_list_changes_command` | 直接列 `SQLiteChangeStore` |
| `serve-tools` | `cli.py::_serve_tools_command` | 创建 FastAPI 应用并启动 uvicorn |

## 2.1 Run Lab UI 入口

```text
cli.py::_serve_ui_command(args) -> int
  -> create_ui_app(settings) -> FastAPI
  -> uvicorn.run(app, host=args.host, port=args.port)

浏览器
  -> POST /api/analysis-runs
  -> ui_app.py::run_analysis(request: AnalysisRunRequest) -> AnalysisRunView
       ├─ InMemoryRunEventCollector() -> collector
       ├─ runtime.py::build_runtime(
       │      settings,
       │      run_event_sink=collector
       │    ) -> Runtime
       ├─ runtime.service.run(request.exception, roles=request.roles) -> AnalysisResult
       ├─ runtime.audit_sink.list_events(result.task_id) -> list[AuditEvent]
       └─ application/run_view.py::build_view_from_events(
              result=result,
              events=collector.events(),
              raw_exception=request.exception,
              audit_events=audit_events,
              trace_url=...
            ) -> AnalysisRunView

浏览器
  -> GET /api/analysis-runs/{task_id}
  -> ui_app.py::get_analysis_run(task_id) -> AnalysisRunView
       ├─ SQLiteTaskStore.get(task_id) -> TaskRecord | None
       ├─ SQLiteAuditSink.list_events(task_id) -> list[AuditEvent]
       └─ build_view_from_audit(task, audit_events, trace_url) -> AnalysisRunView
```

`ui_app.py` 不复制分析逻辑：POST 只调用 `AnalysisService.run`，GET 只读取任务和审计事件；步骤来自 `run_events.py` 收集的事件或 `run_view.py` 的审计回退映射。

### 自然语言输入抽取

```text
POST /api/input-extractions
  -> ui_app.py::extract_input(request: InputExtractionRequest)
       ├─ 校验 model_backend == higress
       ├─ runtime.py::build_runtime(settings) -> Runtime
       │     └─ runtime.model -> ModelGateway
       ├─ application/input_extraction.py::InputExtractionService.extract(raw_text)
       │     ├─ _strip_json_fence(response.content)
       │     ├─ ProcurementExceptionDraft.model_validate(payload)
       │     ├─ 生成 exception_id
       │     └─ 计算 missing_fields / clarifying_questions
       └─ return InputExtractionResult -> 页面填入结构化表单
```

### 自然语言输出渲染

```text
POST /api/analysis-runs/{task_id}/narrative
  -> ui_app.py::render_narrative(task_id, request)
       ├─ 校验 model_backend == higress
       ├─ build_runtime(settings) -> Runtime
       ├─ runtime.task_store.get(task_id) -> TaskRecord
       ├─ application/narration.py::NarrationService.render(task)
       │     ├─ 读取 task.suggestion
       │     ├─ ModelRequest(messages=[system, user], metadata)
       │     └─ model.complete(request) -> ModelResponse
       └─ return NarrationResult(task_id, narrative, model, usage)
```

## 3. 只读分析链路

### 3.1 从 CLI 到运行时

```text
cli.py::_run_command(args: Namespace) -> int
  ├─ Path(args.input).read_text() + json.loads()
  │     -> dict（采购异常 JSON）
  ├─ cli.py::_settings_with_overrides(args) -> Settings
  ├─ runtime.py::build_runtime(settings: Settings) -> Runtime
  │     ├─ JSONModelProfileRegistry(settings.model_profiles_path)
  │     │     -> profiles.validate_alias(
  │     │          settings.model_alias,
  │     │          required_capabilities={"structured_output"},
  │     │          min_context_window=settings.model_min_context_tokens,
  │     │          require_fallback=settings.model_fallback_required
  │     │        ) -> list[ModelProfile]
  │     ├─ runtime.py::_load_pricing_rules(Path(settings.agentos_data_dir))
  │     │     -> dict[str, dict] | None
  │     ├─ OpenTelemetryTraceSink(
  │     │     console_export=settings.otel_console_export,
  │     │     service_name=settings.otel_service_name,
  │     │     environment=settings.otel_environment,
  │     │     otlp_export=settings.effective_otel_otlp_export(),
  │     │     otlp_endpoint=settings.otlp_traces_endpoint(),
  │     │     otlp_headers=settings.otlp_headers(),
  │     │     metrics_console_export=settings.otel_metrics_console_export
  │     │   ) -> OpenTelemetryTraceSink
  │     ├─ runtime.py::_build_model(settings, allowed_models, trace_sink)
  │     │     -> FakeModel | HigressModelGateway
  │     ├─ SQLiteTaskStore(settings.agentos_db_path)
  │     ├─ SQLiteAuditSink(settings.agentos_db_path)
  │     ├─ runtime.py::_build_tools(settings, trace_sink)
  │     │     -> JSONFileProcurementTools | McpProcurementToolGateway
  │     ├─ ChromaEvidenceProvider(
  │     │      settings.agentos_evidence_path,
  │     │      top_k=settings.evidence_top_k,
  │     │      min_similarity=settings.evidence_min_similarity
  │     │    ) -> EvidenceProvider
  │     └─ AnalysisService(
  │            model_alias=settings.model_alias,
  │            model=model,
  │            tools=tools,
  │            evidence_provider=evidence_provider,
  │            task_store=task_store,
  │            audit_sink=audit_sink,
  │            trace_sink=trace_sink,
  │            max_total_tokens=settings.model_max_total_tokens,
  │            model_costs=model_costs,
  │            pricing_rules=pricing_rules,
  │            max_steps=settings.graph_max_steps,
  │            capture_otel_content=settings.otel_capture_content
  │          ) -> AnalysisService
  └─ runtime.service.run(
         payload,
         task_id=args.task_id,
         roles=args.role
       ) -> AnalysisResult
```

`build_runtime` 在装配过程中还会创建 `OpenTelemetryTraceSink`；正常退出 `with build_runtime(...)` 时关闭任务库、审计库和 trace sink。

### 3.2 `AnalysisService.run` 主序列

```text
application/service.py::AnalysisService.run(
  exception_payload: Mapping[str, Any],
  task_id: str | None,
  roles: Iterable[str] | None
) -> AnalysisResult
  ├─ task_id = 给定值或 task-<uuid>
  ├─ TaskRecord(status="running", ...)
  ├─ task_store.save(running_record) -> None
  ├─ audit_sink.record(AuditEvent(event_type="task_received", ...)) -> None
  ├─ compiled_graph.invoke(
  │      initial_state: AnalysisState,
  │      config={"configurable": {"thread_id": task_id},
  │              "recursion_limit": self._max_steps}
  │    ) -> final_state: dict
  ├─ self._build_final_record(
  │      task_id, trace_id, payload, created_at, final_state
  │    ) -> TaskRecord
  ├─ task_store.save(final_record) -> None
  ├─ audit_sink.record(AuditEvent(event_type="task_completed"/"task_failed", ...)) -> None
  └─ return final_record.to_result() -> AnalysisResult
```

`AnalysisService.__init__` 在创建服务时调用：

```text
application/graph.py::build_analysis_graph(
  model=ModelGateway,
  tools=ProcurementToolGateway,
  evidence_provider=EvidenceProvider,
  audit_sink=AuditSink,
  trace_sink=TraceSink,
  model_alias=str,
  max_total_tokens=int | None,
  model_costs=Mapping[str, tuple[float, float]] | None,
  pricing_rules=Mapping[str, Mapping[str, Any]] | None,
  capture_otel_content=bool,
  checkpointer=InMemorySaver | SqliteSaver
) -> 编译后的 LangGraph 图
```

### 3.3 分析状态图

```text
START
  -> validate_input(state: AnalysisState) -> dict
  -> route_after_validate(state) -> str
       ├─ "gather_context" -> gather_context(...)
       └─ END
  -> gather_context(state) -> dict
  -> route_after_gather(state) -> str
       ├─ "retrieve_evidence" -> retrieve_evidence(...)
       └─ END
  -> retrieve_evidence(state) -> dict
  -> route_after_evidence(state) -> str
       ├─ "generate_suggestion" -> generate_suggestion(...)
       └─ END
  -> generate_suggestion(state) -> dict
  -> END
```

每个节点的调用：

| 节点 | 调用 | 传入 | 返回/结果 |
|---|---|---|---|
| `validate_input` | `ProcurementException.model_validate` | `state["exception_raw"]` | `ProcurementException`；写入 `state["exception"]` |
| `validate_input` | `_failure` | 错误码、消息、details | 失败 state |
| `gather_context` | `tools.inventory` | `exception.material_id` | `InventorySnapshot` |
| `gather_context` | `tools.contract` | `exception.material_id` | `ContractSnapshot` |
| `gather_context` | `tools.budget` | `exception.material_id` | `BudgetSnapshot` |
| `gather_context` | `_context_warnings` | 库存、合同、预算快照 | `list[str]` |
| `gather_context` | `audit_sink.record` | `AuditEvent(event_type="context_loaded")` | `None` |
| `retrieve_evidence` | `EvidenceProvider.retrieve` | `query`、`allowed_roles=roles` | `list[EvidenceRef]` |
| `retrieve_evidence` | `audit_sink.record` | `AuditEvent(event_type="evidence_retrieved")` | `None` |
| `generate_suggestion` | `_build_messages` | 异常、库存、合同、预算、证据、warnings | `list[ChatMessage]` |
| `generate_suggestion` | `model.complete` | `ModelRequest` | `ModelResponse` |
| `generate_suggestion` | `_langfuse_usage_details` | `response.usage` | Langfuse usage 字典 |
| `generate_suggestion` | `_parse_model_suggestion` | `response.content`、异常、证据索引、warnings | `PurchaseSuggestion` |
| `generate_suggestion` | `audit_sink.record` | `AuditEvent(event_type="suggestion_generated")` | `None` |
| `route_after_*` | 状态判断 | `state` | 下一个节点名或 `END` |

失败分支（返回失败 state，不进入后续节点）：

- 输入非法：`INVALID_INPUT`；
- 工具数据缺失/工具调用失败：对应 Tool 错误码；
- 证据为空：`EVIDENCE_NOT_FOUND`；
- 模型调用失败：`MODEL_INVOCATION_FAILED` 等；
- 模型输出不是合法建议：`MODEL_OUTPUT_INVALID`；
- 模型 token 超预算：`BUDGET_EXCEEDED`。

### 3.4 模型、工具、证据的具体调用

```text
graph.py::_build_messages(
  exception: ProcurementException,
  inventory: InventorySnapshot,
  contract: ContractSnapshot,
  budget: BudgetSnapshot,
  evidence: list[EvidenceRef],
  warnings: list[str]
) -> list[ChatMessage]

graph.py::generate_suggestion
  -> ModelRequest(
       model_alias="procurement-analysis",
       messages=messages,
       metadata={
         "task_id": ...,
         "trace_id": ...,
         "exception_id": ...,
         "material_id": ...,
         "warnings": ...,
         "evidence_ids": [...]
       }
     )
  -> model.complete(request) -> ModelResponse

models.py::FakeModel.complete(request) -> ModelResponse
  └─ 返回固定 JSON 建议，不访问网络

models.py::HigressModelGateway.complete(request) -> ModelResponse
  -> _complete(span, request)
     -> client.chat.completions.create(
          model=request.model_alias,
          messages=[...],
          temperature=...,
          max_tokens=...,        # 如果配置了输出上限
          extra_headers=...
        )
     -> 解析 choices[0].message、reasoning_content、usage、实际模型
     -> ModelResponse(content, model, usage, reasoning)

graph.py::_parse_model_suggestion(
  content,
  exception,
  evidence_by_id,
  context_warnings
) -> PurchaseSuggestion
  ├─ json.loads(_extract_json_object(content))
  ├─ SuggestionDraft.model_validate(payload)
  ├─ 校验 exception_id、material_id、evidence_id
  └─ 补 suggestion_id/version/evidence
```

本地工具链：

```text
graph.py::gather_context
  -> JSONFileProcurementTools.inventory(material_id) -> InventorySnapshot
       -> _load("inventory.json", InventorySnapshot) -> dict[str, InventorySnapshot]
       -> _find(records, material_id, "库存") -> InventorySnapshot

  -> JSONFileProcurementTools.contract(material_id) -> ContractSnapshot
       -> _load("contracts.json", ContractSnapshot)
       -> _find(records, material_id, "合同") -> ContractSnapshot

  -> JSONFileProcurementTools.budget(material_id) -> BudgetSnapshot
       -> _load("budgets.json", BudgetSnapshot)
       -> _find(records, material_id, "预算") -> BudgetSnapshot
```

证据检索链：

```text
graph.py::retrieve_evidence
  -> EvidenceProvider.retrieve(
       query = f"{exception_type} {material_id} {description}",
       allowed_roles = set(state["caller_roles"])
     ) -> list[EvidenceRef]
       -> _active_documents(allowed_roles, as_of or date.today())
       -> embed(query) -> 查询本地 Chroma
       -> 过滤相似度/权限/版本/有效期
       -> 返回 EvidenceRef 列表
  -> 若为空，返回 EVIDENCE_NOT_FOUND
```

## 4. 受治理变更链路

### 4.1 提交变更

```text
cli.py::_submit_change_command(args) -> int
  ├─ _settings_with_overrides(args) -> Settings
  ├─ BusinessPatch(
  │     purchase_request_id=args.purchase_request_id,
  │     new_quantity=args.new_quantity,
  │     expected_version=args.expected_version,
  │     reason=args.reason
  │   ) -> BusinessPatch
  ├─ build_change_runtime(settings) -> ChangeRuntime
  │     ├─ SQLiteTaskStore(settings.agentos_db_path)
  │     ├─ SQLiteChangeStore(settings.agentos_db_path)
  │     ├─ SQLiteAuditSink(settings.agentos_db_path)
  │     ├─ OpenTelemetryTraceSink(...)
  │     ├─ JSONUserDirectory(settings.agentos_users_path)
  │     ├─ FakeErpGateway(
  │     │    settings.fake_erp_db_path,
  │     │    settings.fake_erp_requests_path
  │     │  )
  │     ├─ _build_tools(settings, trace_sink)
  │     ├─ OpaPolicyDecisionPoint(
  │     │    policy_dir=settings.policy_dir,
  │     │    opa_path=settings.opa_path,
  │     │    timeout_seconds=settings.opa_timeout_seconds
  │     │  )
  │     ├─ SqliteSaver(checkpointer_conn)
  │     └─ ChangeService(...) -> ChangeService
  └─ runtime.change_service.submit_change(
         args.task_id,
         patch,
         actor_id=args.actor
       ) -> PurchaseRequestChange
```

`ChangeService.submit_change` 内部序列：

```text
application/change_service.py::ChangeService.submit_change(
  task_id, patch, actor_id
) -> PurchaseRequestChange
  ├─ BusinessPatch.model_validate(patch)（如果不是 BusinessPatch）
  ├─ _task_store.get(task_id) -> TaskRecord | None
  │     ├─ 不存在 -> TaskNotFoundError
  │     └─ 非 completed/无 suggestion -> SuggestionUnavailableError
  ├─ _resolve_actor(actor_id) -> User | None
  │     └─ 无 procurement_user/manager 角色 -> AuthorizationError
  ├─ compute_change_identity(task_id, suggestion_id, patch, requested_by)
  │     -> (idempotency_key, change_id)
  ├─ _change_store.get_change_by_idempotency(idempotency_key)
  │     └─ 已存在 -> 返回已有变更（幂等重放）
  ├─ _erp.get_purchase_request(purchase_request_id) -> PurchaseRequestSnapshot
  ├─ _change_store.list_active_changes_for_request(...) -> list[PurchaseRequestChange]
  ├─ 创建 PurchaseRequestChange(status="evaluating") 并 save_change
  ├─ _audit(change_requested)
  ├─ _graph.invoke(initial_state, config) -> dict
  │     ├─ evaluate_policy(state) -> dict
  │     │     ├─ _erp.get_purchase_request(...) -> PurchaseRequestSnapshot
  │     │     ├─ _tools.contract(material_id) -> ContractSnapshot
  │     │     ├─ _tools.budget(material_id) -> BudgetSnapshot
  │     │     ├─ _policy_engine.evaluate(policy_input) -> PolicyDecision
  │     │     └─ 返回 policy_decision + status
  │     ├─ route_after_policy(state) -> "request_approval" | "end"
  │     ├─ request_approval(state) -> interrupt(...) -> 审批恢复后返回 approval_decision
  │     └─ 返回 final state
  └─ _finalize_submission(change, result, trace_id, actor) -> PurchaseRequestChange
        ├─ need_approval -> 创建 ApprovalRecord，状态 pending_approval
        ├─ allowed -> _new_outbox(change) -> save_change_and_outbox，状态 queued
        ├─ denied -> 状态 denied
        └─ 其他 -> _mark_failed，状态 failed
```

策略调用：

```text
application/change_graph.py::build_change_graph.<locals>.evaluate_policy(state)
  ├─ PurchaseRequestChange.model_validate(state["change"])
  ├─ erp.get_purchase_request(change.patch.purchase_request_id)
  ├─ tools.contract(change.material_id)
  ├─ tools.budget(change.material_id)
  ├─ policy_input = {
  │    "change": {...},
  │    "purchase_request": {...},
  │    "contract": {...},
  │    "budget": {...},
  │    "actor_roles": [...],
  │    "as_of": ...,
  │    "duplicate_submission": ...
  │  }
  └─ policy_engine.evaluate(policy_input) -> PolicyDecision
```

`OpaPolicyDecisionPoint.evaluate`：

```text
adapters/opa.py::OpaPolicyDecisionPoint.evaluate(input_data)
  ├─ 写临时 input JSON
  ├─ subprocess.run(
  │    [opa, "eval", "--data", policy_dir, "--input", input_file,
  │     "--format=json", "data.agentos.procurement.decision"]
  │  ) -> 进程输出
  ├─ 解析 JSON 中的 decision
  └─ return PolicyDecision(outcome, reasons, requested_amount, ...)
```

审批请求：

```text
application/change_graph.py::build_change_graph.<locals>.request_approval(state)
  -> interrupt({
       "change_id": ...,
       "task_id": ...,
       "policy": ...
     })
  -> 审批恢复后返回 {"approval_decision": ...}
```

### 4.2 审批/拒绝

```text
cli.py::_decide_approval_command(args) -> int
  ├─ _settings_with_overrides(args) -> Settings
  ├─ build_change_runtime(settings) -> ChangeRuntime
  └─ runtime.change_service.decide_approval(
       args.change_id,
       actor_id=args.actor,
       decision="approve" | "reject",
       reason=args.reason
     ) -> PurchaseRequestChange
```

`ChangeService.decide_approval` 序列：

```text
application/change_service.py::ChangeService.decide_approval(
  change_id, actor_id, decision, reason, now=None
) -> PurchaseRequestChange
  ├─ _require_change(change_id) -> PurchaseRequestChange
  ├─ _resolve_actor(actor_id) -> User | None
  │     ├─ 非 procurement_manager -> AuthorizationError
  │     └─ actor_id == requested_by -> AuthorizationError（职责分离）
  ├─ 校验 status == pending_approval 且 approval.status == pending
  ├─ 校验审批未超过 timeout_at
  ├─ _graph.invoke(
  │      Command(resume={
  │        "decision": decision,
  │        "actor_id": actor_id,
  │        "reason": reason
  │      }),
  │      config={"configurable": {"thread_id": change.change_id},
  │              "recursion_limit": ...}
  │    ) -> dict
  ├─ 构造 approval（approved/rejected）
  ├─ approve -> _new_outbox(change, now) -> save_change_and_outbox，状态 queued
  ├─ reject -> save_change，状态 rejected
  └─ 返回更新后的 PurchaseRequestChange
```

### 4.3 Outbox 写回

```text
cli.py::_process_outbox_command(args) -> int
  ├─ _settings_with_overrides(args) -> Settings
  ├─ _parse_now(args.now) -> datetime | None
  ├─ build_change_runtime(settings) -> ChangeRuntime
  └─ runtime.change_service.process_outbox(
       now=now,
       limit=args.limit
     ) -> list[PurchaseRequestChange]
```

`ChangeService.process_outbox`：

```text
application/change_service.py::ChangeService.process_outbox(
  now, limit
) -> list[PurchaseRequestChange]
  ├─ change_store.claim_due_outbox(
  │      now=now,
  │      lease_seconds=settings.outbox_lease_seconds,
  │      limit=batch_size
  │    ) -> list[OutboxEntry]
  ├─ 对每个 entry：
  │     ├─ change_store.get_change(entry.change_id) -> PurchaseRequestChange
  │     ├─ _write_is_authorized(change) -> bool
  │     │     ├─ 未授权 -> 保存 manual_review
  │     │     └─ 已授权：
  │     │         ├─ 状态置 processing
  │     │         ├─ 记录 write_attempt_started
  │     │         ├─ erp.apply_change(change, entry.idempotency_key)
  │     │         │      -> WriteOutcome
  │     │         ├─ _apply_write_outcome(change, entry, outcome, now, trace_id)
  │     │         │      -> PurchaseRequestChange
  │     │         └─ 保存变更/Outbox，必要时状态变为 succeeded / queued / manual_review
  └─ return list[PurchaseRequestChange]
```

`FakeErpGateway.apply_change`：

```text
adapters/fake_erp.py::FakeErpGateway.apply_change(
  change: PurchaseRequestChange,
  idempotency_key: str
) -> WriteOutcome
  ├─ 查询幂等表
  ├─ 已存在则返回之前的 WriteOutcome（幂等重放）
  ├─ 检查目标版本/状态
  ├─ 应用数量变化
  ├─ 保存结果
  └─ 返回 WriteOutcome(succeeded/retryable_failure/...)
```

### 4.4 其他变更命令

```text
cli.py::_expire_approvals_command(args)
  -> ChangeService.expire_approvals(now=...) -> list[PurchaseRequestChange]

cli.py::_show_change_command(args)
  -> SQLiteChangeStore.get_change(change_id) -> PurchaseRequestChange | None

cli.py::_list_changes_command(args)
  -> SQLiteChangeStore.list_changes(status) -> list[PurchaseRequestChange]
```

## 5. FastAPI 与 MCP 只读工具链路

### 5.1 本地 FastAPI 端点

```text
cli.py::_serve_tools_command(args)
  -> JSONFileProcurementTools(settings.agentos_data_dir) -> tools
  -> api/tool_service.py::create_tool_app(
       tools,
       public_base_url=args.public_base_url
     ) -> FastAPI
  -> uvicorn.run(app, host=args.host, port=args.port)
```

端点调用：

```text
GET /tools/inventory?material_id=MOTOR-42
  -> create_tool_app.<locals>.inventory(material_id) -> InventorySnapshot
  -> JSONFileProcurementTools.inventory(material_id) -> InventorySnapshot

GET /tools/contract?material_id=MOTOR-42
  -> create_tool_app.<locals>.contract(material_id) -> ContractSnapshot
  -> JSONFileProcurementTools.contract(material_id) -> ContractSnapshot

GET /tools/budget?material_id=MOTOR-42
  -> create_tool_app.<locals>.budget(material_id) -> BudgetSnapshot
  -> JSONFileProcurementTools.budget(material_id) -> BudgetSnapshot

GET /health
  -> create_tool_app.<locals>.health() -> {"status": "ok"}
```

### 5.2 应用通过 MCP 调工具

```text
graph.py::gather_context
  -> McpProcurementToolGateway.inventory(material_id) -> InventorySnapshot
       -> _call_tool(
            "inventory",
            {"material_id": material_id}
          ) -> dict
            -> anyio.run(_call_tool_async, "inventory", arguments)
            -> SSE / session.call_tool("inventory", arguments)
            -> Higress MCP Server
            -> FastAPI /tools/inventory?material_id=...
            -> JSON 响应
            -> _parse_response(text, "inventory") -> dict
       -> _validate(InventorySnapshot, payload) -> InventorySnapshot
```

可替换的本地路径：

```text
JSONFileProcurementTools.inventory(material_id) -> InventorySnapshot
McpProcurementToolGateway.inventory(material_id) -> InventorySnapshot
```

两者都实现 `ports.ProcurementToolGateway`，由 `runtime.py::_build_tools` 按 `settings.tool_backend` 选择。

## 6. 运行时装配关系

```text
build_runtime(settings):
  model:        FakeModel | HigressModelGateway
  tools:        JSONFileProcurementTools | McpProcurementToolGateway
  evidence:     ChromaEvidenceProvider
  task_store:   SQLiteTaskStore
  audit_sink:   SQLiteAuditSink
  trace_sink:   OpenTelemetryTraceSink
  service:      AnalysisService
               └─ 编译 build_analysis_graph(...)

build_change_runtime(settings):
  users:        JSONUserDirectory
  erp:          FakeErpGateway
  tools:        JSONFileProcurementTools | McpProcurementToolGateway
  policy:       OpaPolicyDecisionPoint
  task_store:   SQLiteTaskStore
  change_store: SQLiteChangeStore
  audit_sink:   SQLiteAuditSink
  trace_sink:   OpenTelemetryTraceSink
  checkpointer: SqliteSaver
  service:      ChangeService
               └─ 编译 build_change_graph(...)
```

## 7. 观测与评测旁路

### 7.1 Trace 和成本

```text
AnalysisService.run
  -> trace_sink.span("procurement_analysis", attributes)
     └─ 根 AGENT span

gather_context
  -> trace_sink.span("tool.inventory"/"tool.contract"/"tool.budget")
  -> 若使用 MCP：
       McpProcurementToolGateway.inventory/contract/budget
         -> trace_sink.span("mcp.tools.call")

retrieve_evidence
  -> trace_sink.span("evidence.search")

generate_suggestion
  -> trace_sink.span("model.call", ...)
     ├─ model.complete(request)
     │    └─ 若使用 HigressModelGateway：
     │         complete -> _complete -> trace_sink.span("gateway.request")
     ├─ ModelResponse.usage -> _langfuse_usage_details(...)
     │      -> langfuse.observation.usage_details
     ├─ model 的实际名称 -> langfuse.observation.model.name
     ├─ 价期规则 -> langfuse.observation.metadata.pricing_period
     └─ OpenTelemetryTraceSink -> OTLP v4 -> Langfuse
```

变更侧：

```text
ChangeService.submit_change
  -> trace_sink.span("change.submit")
  -> ChangeGraph.evaluate_policy -> trace_sink.span("policy.evaluate")
  -> ChangeService.decide_approval -> trace_sink.span("change.approval")
  -> ChangeService.process_outbox
       -> trace_sink.span("outbox.process")
       -> trace_sink.span("erp.write")
```

`OpenTelemetryTraceSink.span` 会创建 OTel span；`BaggageSpanProcessor` 把 trace 级属性传播到子 span；`SpanMetricsProcessor` 统计 span 数量、时延和 token。Langfuse 负责 trace、token、成本可视化，业务 Audit 仍写 SQLite。

### 7.2 Promptfoo 评测旁路

```text
evals/promptfoo_provider.py::call_api(prompt, options, context)
  -> _cases() -> golden case
  -> _run_analysis(case, options) 或 _run_evidence(case, options)
       -> build_runtime(settings)
       -> AnalysisService.run(payload, roles=...)
       -> summary_line(...) -> str

evals/redteam_provider.py::call_api(prompt, options, context)
  -> build_runtime(settings)
  -> AnalysisService.run(payload)
  -> JSON output（status、错误码、建议、side_effects）
```

Promptfoo 不改变业务写入路径，它只是调用真实分析服务并评估输出。

## 8. 关键函数签名速查

```text
cli.py::main() -> int

runtime.py::build_runtime(settings: Settings) -> Runtime
runtime.py::build_change_runtime(settings: Settings) -> ChangeRuntime

service.py::AnalysisService.run(
  exception_payload: Mapping[str, Any],
  task_id: str | None = None,
  roles: Iterable[str] | None = None
) -> AnalysisResult

graph.py::build_analysis_graph(
  model: ModelGateway,
  tools: ProcurementToolGateway,
  evidence_provider: EvidenceProvider,
  audit_sink: AuditSink,
  trace_sink: TraceSink,
  model_alias: str,
  max_total_tokens: int | None = None,
  model_costs: Mapping[str, tuple[float, float]] | None = None,
  pricing_rules: Mapping[str, Mapping[str, Any]] | None = None,
  capture_otel_content: bool = True,
  checkpointer: Any = None
) -> CompiledGraph

application/change_graph.py::build_change_graph(
  policy_engine: PolicyDecisionPoint,
  erp: ErpGateway,
  tools: ProcurementToolGateway,
  trace_sink: TraceSink,
  checkpointer: Any
) -> CompiledGraph

application/input_extraction.py::InputExtractionService.extract(
  raw_text: str
) -> InputExtractionResult

application/narration.py::NarrationService.render(
  task: TaskRecord
) -> NarrationResult

graph.py::_parse_model_suggestion(
  content: str,
  exception: ProcurementException,
  evidence_by_id: Mapping[str, EvidenceRef],
  context_warnings: list[str]
) -> PurchaseSuggestion

change_service.py::ChangeService.submit_change(
  task_id: str,
  patch: BusinessPatch | Mapping[str, Any],
  actor_id: str
) -> PurchaseRequestChange

change_service.py::ChangeService.decide_approval(
  change_id: str,
  actor_id: str,
  decision: str,
  reason: str,
  now: datetime | None = None
) -> PurchaseRequestChange

change_service.py::ChangeService.process_outbox(
  now: datetime | None = None,
  limit: int | None = None
) -> list[PurchaseRequestChange]

adapters/tools.py::JSONFileProcurementTools.inventory(material_id: str) -> InventorySnapshot
adapters/tools.py::JSONFileProcurementTools.contract(material_id: str) -> ContractSnapshot
adapters/tools.py::JSONFileProcurementTools.budget(material_id: str) -> BudgetSnapshot

adapters/evidence.py::ChromaEvidenceProvider.retrieve(
  query: str,
  allowed_roles: set[str],
  as_of: date | None = None
) -> list[EvidenceRef]

adapters/models.py::FakeModel.complete(request: ModelRequest) -> ModelResponse
adapters/models.py::HigressModelGateway.complete(request: ModelRequest) -> ModelResponse

adapters/opa.py::OpaPolicyDecisionPoint.evaluate(
  input_data: Mapping[str, Any]
) -> PolicyDecision

adapters/fake_erp.py::FakeErpGateway.apply_change(
  change: PurchaseRequestChange,
  idempotency_key: str
) -> WriteOutcome

adapters/mcp_tools.py::McpProcurementToolGateway.inventory(material_id: str) -> InventorySnapshot
```

## 9. 失败路径对照

| 位置 | 失败/分支 | 结果 |
|---|---|---|
| `AnalysisService.run` | 输入不是 Mapping | `TypeError` |
| `validate_input` | 输入不合法 | `INVALID_INPUT`，任务 failed |
| `gather_context` | 工具错误 | 对应 Tool 错误，任务 failed |
| `retrieve_evidence` | 无证据 | `EVIDENCE_NOT_FOUND`，不调用模型 |
| `generate_suggestion` | 模型调用失败 | `MODEL_INVOCATION_FAILED` 等 |
| `generate_suggestion` | token 超预算 | `BUDGET_EXCEEDED` |
| `generate_suggestion` | 输出/引用不合法 | `MODEL_OUTPUT_INVALID` |
| `ChangeService.submit_change` | 任务不存在 | `TaskNotFoundError` |
| `ChangeService.submit_change` | 无可用建议 | `SuggestionUnavailableError` |
| `ChangeService.submit_change` | 角色不允许 | `AuthorizationError` |
| 策略评估 | `deny` | 变更状态 `denied`，不写 Outbox |
| 策略评估 | `need_approval` | 暂停在审批，状态 `pending_approval` |
| `decide_approval` | 角色不允许/自审 | `AuthorizationError` |
| `decide_approval` | 超时或状态不符 | `ChangeStateError` |
| 审批拒绝 | `reject` | 状态 `rejected`，不入 Outbox |
| `process_outbox` | 未授权写回 | `manual_review` |
| `process_outbox` | ERP 超时/部分成功/冲突/重试耗尽 | `manual_review` |
| `process_outbox` | ERP 成功 | 状态 `succeeded`，幂等重放不重复写 |