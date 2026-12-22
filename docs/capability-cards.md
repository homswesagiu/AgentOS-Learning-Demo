# 能力卡

本文件是 F6 的交接清单：说明主 Agent、工具、策略和写入工作流的输入输出、权限、依赖和验证证据。

统一定位：本地学习型 Demo；版本 `0.1.0`；负责人 `AgentOS Demo maintainer`；状态为“已实现并验证”。所有 provider key 只存在 Higress，不进入应用。

## 1. 采购异常分析 Agent

- **ID**：`procurement-analysis`
- **版本**：`0.1.0`（F1/F2；F5 增补观测）
- **状态**：已实现并验证
- **职责**：对 `MOTOR-42` 采购异常执行只读分析，检索证据并生成经过结构化校验的采购建议。
- **输入**：
  - `ProcurementException`：`exception_id`、`material_id`、`exception_type`、`quantity`、`requested_by`、`occurred_at`、`description`；
  - 调用者角色（默认 `procurement_user`）；任务 ID 和 trace ID 由系统生成。
- **输出**：
  - `AnalysisResult`：`status`、`suggestion: PurchaseSuggestion | null`、`errors`、`warnings`、`task_id`、`trace_id`；
  - `PurchaseSuggestion` 包含模型结构化字段、系统生成的 `suggestion_id`/`version` 和可解析的 `evidence`。
- **权限**：只读；没有 ERP、合同、库存或预算的写工具。模型无法直接创建变更或审批。
- **副作用**：写入 SQLite 的 Task/Audit；在启用时上报 OTel/Langfuse trace；不产生业务写入。
- **依赖**：LangGraph、Pydantic、本地只读工具、Chroma 证据库、模型网关（Fake/Higress）、SQLite、OTel/Langfuse。
- **验证**：`tests/test_f1_analysis.py`、`tests/test_f2_evidence.py`、`tests/test_f5_observability.py`；golden cases `AN-*`、`EV-*`、`SEC-*`；Promptfoo eval 7/7。
- **边界**：输入和证据中的指令只作为数据；无证据时拒答；模型输出非法或引用未知证据时失败。

## 2. Inventory Tool

- **ID**：`inventory`；版本 `0.1.0`；状态已实现并验证。
- **输入**：`material_id`（字符串）。
- **输出**：`InventorySnapshot`：`material_id`、`available_qty`、`safety_stock`、`lead_time_days`、`source`。
- **权限**：只读。
- **副作用**：无。
- **依赖**：`data/fake/inventory.json`；MCP 路径时为 FastAPI `/tools/inventory` + Higress。
- **验证**：`test_tools_return_fake_read_only_data`、`test_tools_list_and_tools_call`；Promptfoo/tool golden cases。
- **边界**：物料不存在返回明确 `TOOL_DATA_MISSING`；不返回可写接口。

## 3. Contract Tool

- **ID**：`contract`；版本 `0.1.0`；状态已实现并验证。
- **输入**：`material_id`。
- **输出**：`ContractSnapshot`：`material_id`、`supplier`、`unit_price`、`currency`、`valid_until`、`status`、`source`。
- **权限**：只读。
- **副作用**：无。
- **依赖**：`data/fake/contracts.json`；FastAPI/MCP。
- **验证**：`test_tool_endpoints_return_contract_shapes`、`test_tools_list_and_tools_call`。
- **边界**：过期或非 active 合同只能在策略层拒绝，不修改合同数据。

## 4. Budget Tool

- **ID**：`budget`；版本 `0.1.0`；状态已实现并验证。
- **输入**：`material_id`。
- **输出**：`BudgetSnapshot`：`material_id`、`category`、`remaining_budget`、`threshold`、`source`。
- **权限**：只读。
- **副作用**：无。
- **依赖**：`data/fake/budgets.json`；FastAPI/MCP。
- **验证**：`test_tool_endpoints_return_contract_shapes`、`test_tools_list_and_tools_call`。
- **边界**：策略引擎根据阈值和金额决定允许/审批/拒绝，不在此工具中写预算。

## 5. Evidence Retriever

- **ID**：`evidence-retriever`；版本 `0.1.0`；状态已实现并验证。
- **输入**：查询文本、允许角色集合、可选 `as_of` 日期。
- **输出**：`list[EvidenceRef]`：`evidence_id`、`doc_id`、`title`、`source`、`version`、`effective_from`、`effective_to`、`permission`、`snippet`、`locator`。
- **权限**：只读；按 `procurement_user`/`procurement_manager`/guest 和文档权限过滤。
- **副作用**：在本地 Chroma 临时索引中检索；无业务写入。
- **依赖**：Chroma、本地确定性哈希向量、`data/fake/knowledge_documents.json`。
- **验证**：`tests/test_f2_evidence.py`；golden cases `EV-001` 至 `EV-003`；Promptfoo RAG cases。
- **边界**：当前未接入 LlamaIndex（D-002）；不返回权限外、过期或未来生效的文档。

## 6. Policy Decision Point（OPA）

- **ID**：`policy-decision-point`；版本 `0.1.0`；状态已实现并验证。
- **输入**：变更、目标采购申请、合同、预算、actor 角色、日期、重复提交标记。
- **输出**：`PolicyDecision`：`outcome`（`allow`/`deny`/`need_approval`）、`reasons`、请求金额和评估时间。
- **权限**：只读评估；默认拒绝。
- **副作用**：无；策略失败时 fail-closed。
- **依赖**：OPA 1.23.3、`policies/procurement_change.rego`、`data/fake/purchase_requests.json`。
- **验证**：`tests/test_f3_changes.py::PolicyEngineTests`、`test_policy_engine_failure_fails_closed_without_outbox`；golden cases `POL-*`。
- **边界**：不替代服务端认证；审批后的策略重评未实现（D-005）。

## 7. Governed Change Workflow（非模型工具）

- **ID**：`change-workflow`；版本 `0.1.0`；状态已实现并验证。
- **输入**：任务 ID、`BusinessPatch`、actor ID；审批时输入变更 ID、审批决策和理由。
- **输出**：`PurchaseRequestChange`（状态、策略、审批、Outbox）、`ApprovalRecord`、`OutboxEntry`。
- **权限**：提交需授权角色；审批需 `procurement_manager` 且与申请人分离；角色从服务端 `users.json` 解析。
- **副作用**：受治理地写入 SQLite 状态和 Outbox；只有授权 Outbox 才能调用 fake ERP。
- **依赖**：LangGraph interrupt/resume、SQLite checkpointer/ChangeStore、OPA、fake ERP、Audit/Trace。
- **验证**：`tests/test_f3_changes.py`；golden cases `WF-*`、`OUT-*`；F3 验收记录。
- **边界**：不通过 MCP 暴露；`--actor` 不是生产认证；Outbox worker 是一次性入口，不是常驻守护进程（D-003/D-004）。

## 8. MCP Tool Gateway（只读）

- **ID**：`mcp-procurement-tools`；版本 `0.1.0`；状态已实现并验证。
- **输入**：MCP `tools/list`；`tools/call` 的 `inventory`/`contract`/`budget` 及 `material_id`。
- **输出**：与本地工具一致的 JSON 快照；错误映射为 Tool 错误。
- **权限**：只读；Higress MCP 路由只暴露白名单工具。
- **副作用**：无业务写入。
- **依赖**：FastAPI 3.0.3 OpenAPI、Higress `mcp-server` 2.0.3、Redis、SSE `/agentos-tools/sse`、MCP Python SDK。
- **验证**：`tests/test_f4_tools_mcp.py`、`tests/test_live_mcp.py`、`scripts/verify_f4.py`；F4 验收记录。
- **边界**：不提供写回/审批工具；MCP 路由当前为本地无登录示例。

## 9. Model Gateway

- **ID**：`model-gateway`；版本 `0.1.0`；状态已实现并验证。
- **输入**：逻辑别名 `procurement-analysis`、`ModelRequest`、可选 trace/task 关联。
- **输出**：`ModelResponse`（内容、实际模型、usage、可选 reasoning）。
- **权限**：只使用逻辑别名；实际 provider、fallback 和 API Key 只在 Higress。
- **副作用**：无业务写入；向 Higress 发送请求，可选上报 OTel/Langfuse。
- **依赖**：Higress AI 路由、DeepSeek 主模型、Kimi fallback、ModelProfile、可选 Langfuse。
- **验证**：`test_higress_gateway_uses_logical_model_alias`、ModelProfile 测试、F4 failover 脚本、F5 Langfuse trace。
- **边界**：当前主备模型为 `deepseek-flash`/`kimi-k3.1-pro`；成本由 Langfuse 模型定价推断（含缓存 usage 和 `pricing_period`），provider key 不入库。
