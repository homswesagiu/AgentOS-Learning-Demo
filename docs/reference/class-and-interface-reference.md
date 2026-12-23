# 类与接口参考

本文是 `src/agentos` 的类、接口和字段参考，重点回答：

- 这个类是什么、负责什么；
- 接口（Protocol）规定哪些能力；
- Pydantic 业务类的字段是什么意思；
- 谁实现哪个端口；
- 从哪里开始读代码。

代码中的每个模块、类和函数都已有中文 docstring；本文只做面向阅读的汇总。业务链路另见 [architecture.md](../architecture.md)，模块边界见 [architecture.md](../architecture.md)。

字段说明范围：所有 Pydantic 业务/消息对象、`Settings`、状态图和 `Runtime` 的字段都逐项列出；服务和适配器主要说明职责、依赖和关键方法，因为它们的内部字段是实现细节。

## 1. 分层总览

```text
domain/      业务契约：数据结构和状态枚举
ports/       端口：接口和模型消息/审计事件
application/ 用例：只读分析、受治理变更
adapters/    适配器：JSON、SQLite、OPA、ERP、模型、MCP、OTel
runtime.py   装配：把端口和适配器连接起来
config.py    环境配置
errors.py    统一错误类型
```

## 2. 领域契约：`src/agentos/domain/contracts.py`

`StrictModel` 是所有业务模型的基类：禁止额外字段，并去除字符串首尾空格。

### 2.1 输入和只读快照

#### `ProcurementException`

采购异常输入。

| 字段 | 类型 | 作用 |
|---|---|---|
| `exception_id` | `str` | 异常单 ID |
| `material_id` | `str` | 物料 ID |
| `exception_type` | `str` | 异常类型，例如 `purchase_price_anomaly` |
| `quantity` | `int` | 异常单上的申请数量 |
| `requested_by` | `str` | 申请人显示名 |
| `occurred_at` | `datetime` | 异常发生时间 |
| `description` | `str` | 异常描述 |

#### `ProcurementExceptionDraft`

自然语言抽取得到的采购异常草稿；缺失字段可以为空，确认后再转成 `ProcurementException`。

| 字段 | 类型 | 作用 |
|---|---|---|
| `material_id` | `str \| None` | 物料编号 |
| `exception_type` | `str \| None` | 异常类型，建议使用简短分类 |
| `quantity` | `int \| None` | 采购数量 |
| `requested_by` | `str \| None` | 申请人 |
| `occurred_at` | `datetime \| None` | 发生时间 |
| `description` | `str \| None` | 原始自然语言描述 |
| `missing_fields` | `list[str]` | 仍缺失的字段 |
| `clarifying_questions` | `list[str]` | 需要用户确认的问题 |

#### `InventorySnapshot`

库存只读快照。

| 字段 | 类型 | 作用 |
|---|---|---|
| `material_id` | `str` | 物料 ID |
| `available_qty` | `int` | 当前可用库存 |
| `safety_stock` | `int` | 安全库存水位 |
| `lead_time_days` | `int` | 采购交期天数 |
| `source` | `str` | 数据来源，默认 `inventory` |

#### `ContractSnapshot`

合同只读快照。

| 字段 | 类型 | 作用 |
|---|---|---|
| `material_id` | `str` | 物料 ID |
| `supplier` | `str` | 供应商 |
| `unit_price` | `float` | 合同单价 |
| `currency` | `str` | 币种，默认 `CNY` |
| `valid_until` | `date` | 合同有效期截止日 |
| `status` | `str` | 合同状态，策略要求 `active` |
| `source` | `str` | 数据来源，默认 `contract` |

#### `BudgetSnapshot`

预算只读快照。

| 字段 | 类型 | 作用 |
|---|---|---|
| `material_id` | `str` | 物料 ID |
| `category` | `str` | 预算类别 |
| `remaining_budget` | `float` | 剩余预算 |
| `threshold` | `float` | 需要人工审批的金额阈值 |
| `source` | `str` | 数据来源，默认 `budget` |

#### `EvidenceDocument`

证据文档的原始记录。

| 字段 | 类型 | 作用 |
|---|---|---|
| `doc_id` | `str` | 文档 ID |
| `title` | `str` | 文档标题 |
| `source` | `str` | 文档来源 |
| `version` | `str` | 文档版本 |
| `effective_from` | `date` | 生效开始日 |
| `effective_to` | `date \| None` | 生效结束日；为空表示未失效 |
| `permission` | `str` | 可查看角色 |
| `content` | `str` | 文档正文 |

`validate_effective_range()` 校验 `effective_to` 不早于 `effective_from`。

#### `EvidenceRef`

提供给模型和结果的、可解析的证据引用。

| 字段 | 类型 | 作用 |
|---|---|---|
| `evidence_id` | `str` | 本次检索中的证据 ID |
| `doc_id` | `str` | 原始文档 ID |
| `title` | `str` | 文档标题 |
| `source` | `str` | 文档来源 |
| `version` | `str` | 文档版本 |
| `effective_from` | `date` | 生效开始日 |
| `effective_to` | `date \| None` | 生效结束日 |
| `permission` | `str` | 可查看角色 |
| `snippet` | `str` | 命中的文本片段 |
| `locator` | `str` | 可回到原文的定位信息 |

### 2.2 模型建议

#### `SuggestionDraft`

模型被允许输出的建议草稿；在通过校验前仍视为不可信。

| 字段 | 类型 | 作用 |
|---|---|---|
| `exception_id` | `str` | 对应异常单 |
| `material_id` | `str` | 对应物料 |
| `recommendation` | `str` | 模型给出的建议 |
| `rationale` | `str` | 建议理由 |
| `risk_flags` | `list[str]` | 风险标记 |
| `data_quality_warnings` | `list[str]` | 数据质量提醒 |
| `evidence_ids` | `list[str]` | 模型引用的证据 ID |

#### `PurchaseSuggestion`

经系统校验并补全后，真正对外返回的建议。

在 `SuggestionDraft` 字段之外增加：

| 字段 | 类型 | 作用 |
|---|---|---|
| `suggestion_id` | `str` | 系统生成的建议 ID |
| `version` | `str` | 建议版本，默认 `1` |
| `evidence` | `list[EvidenceRef]` | 已解析的真实证据 |

#### `ErrorInfo`

结构化错误。

| 字段 | 类型 | 作用 |
|---|---|---|
| `code` | `str` | 稳定错误码 |
| `message` | `str` | 用户可读错误消息 |
| `details` | `list[dict]` | 结构化补充信息 |

### 2.3 受治理变更

#### `BusinessPatch`

用户对采购申请提出的业务变更。当前只支持数量变更。

| 字段 | 类型 | 作用 |
|---|---|---|
| `purchase_request_id` | `str` | 目标采购申请 |
| `new_quantity` | `int` | 新的数量 |
| `expected_version` | `int` | 期望的采购申请版本，用于乐观并发检查 |
| `reason` | `str` | 变更理由 |

#### `PurchaseRequestSnapshot`

采购申请当前快照，用于策略评估和版本检查。

| 字段 | 类型 | 作用 |
|---|---|---|
| `purchase_request_id` | `str` | 采购申请 ID |
| `material_id` | `str` | 物料 ID |
| `quantity` | `int` | 当前数量 |
| `unit_price` | `float` | 当前单价 |
| `version` | `int` | 当前版本 |
| `status` | `str` | 申请状态，策略要求 `open` |

#### `User`

服务端解析出的用户身份。

| 字段 | 类型 | 作用 |
|---|---|---|
| `user_id` | `str` | 用户 ID |
| `display_name` | `str` | 显示名 |
| `roles` | `list[str]` | 服务端角色 |

#### `ModelProfile`

逻辑模型别名的能力和价格配置。

| 字段 | 类型 | 作用 |
|---|---|---|
| `alias` | `str` | 应用使用的逻辑别名 |
| `role` | `primary \| fallback` | 主模型或备用模型 |
| `provider` | `str` | provider 名称（仅配置展示） |
| `model` | `str` | 实际模型 ID |
| `capabilities` | `list[str]` | 能力声明，例如 `structured_output` |
| `context_window_tokens` | `int` | 上下文窗口 |
| `input_cost_per_million_usd` | `float \| None` | 可选的应用侧输入成本（当前 live 配置为空） |
| `output_cost_per_million_usd` | `float \| None` | 可选的应用侧输出成本（当前 live 配置为空） |

#### `PolicyDecision`

策略引擎返回的评估结果。

| 字段 | 类型 | 作用 |
|---|---|---|
| `outcome` | `allow \| deny \| need_approval` | 策略结果 |
| `reasons` | `list[str]` | 原因列表 |
| `requested_amount` | `float` | 新数量乘以合同单价得到的申请金额 |
| `policy_version` | `str` | 策略版本 |
| `evaluated_at` | `datetime` | 评估时间 |

#### `ApprovalRecord`

人工审批状态。

| 字段 | 类型 | 作用 |
|---|---|---|
| `approval_id` | `str` | 审批记录 ID |
| `status` | `pending \| approved \| rejected \| timed_out` | 审批状态 |
| `requested_at` | `datetime` | 发起审批时间 |
| `timeout_at` | `datetime` | 审批截止时间 |
| `decided_at` | `datetime \| None` | 决定时间 |
| `decided_by` | `str \| None` | 审批人 |
| `reason` | `str \| None` | 审批理由 |

#### `WriteOutcome`

ERP 写回结果。

| 字段 | 类型 | 作用 |
|---|---|---|
| `status` | `succeeded \| retryable_failure \| conflict \| timed_out \| partial \| permanent_failure` | 写回结果 |
| `message` | `str` | 结果说明 |
| `external_ref` | `str \| None` | ERP 侧引用号 |
| `erp_version` | `int \| None` | 写回后的 ERP 版本 |
| `idempotent_replay` | `bool` | 是否为幂等重放 |

#### `PurchaseRequestChange`

受治理的采购申请变更单；系统拥有它，模型不能直接生成可执行变更。

| 字段 | 类型 | 作用 |
|---|---|---|
| `change_id` | `str` | 变更单 ID |
| `task_id` | `str` | 来源分析任务 |
| `suggestion_id` | `str` | 来源建议 |
| `exception_id` | `str` | 来源异常单 |
| `material_id` | `str` | 物料 ID |
| `idempotency_key` | `str` | 提交幂等键 |
| `patch` | `BusinessPatch` | 业务变更内容 |
| `requested_by` | `str` | 申请人（服务端解析后） |
| `version` | `int` | 变更单版本 |
| `status` | `ChangeStatus` | 变更生命周期状态 |
| `trace_id` | `str` | 关联执行 trace |
| `policy` | `PolicyDecision \| None` | 策略决定 |
| `approval` | `ApprovalRecord \| None` | 审批记录 |
| `outbox_id` | `str \| None` | 关联 Outbox 条目 |
| `write_result` | `WriteOutcome \| None` | ERP 写回结果 |
| `failure_reason` | `str \| None` | 失败或人工处理原因 |
| `created_at` | `datetime` | 创建时间 |
| `updated_at` | `datetime` | 更新时间 |

#### `OutboxEntry`

待写回 ERP 的 Outbox 条目，负责幂等、重试和租约。

| 字段 | 类型 | 作用 |
|---|---|---|
| `outbox_id` | `str` | Outbox 条目 ID |
| `change_id` | `str` | 关联变更单 |
| `idempotency_key` | `str` | 写回幂等键 |
| `status` | `pending \| processing \| succeeded \| manual_review` | Outbox 状态 |
| `attempts` | `int` | 已尝试次数 |
| `max_attempts` | `int` | 最大尝试次数 |
| `next_attempt_at` | `datetime` | 下次重试时间 |
| `lease_until` | `datetime \| None` | 租约到期时间 |
| `last_error` | `str \| None` | 最近一次错误 |
| `external_ref` | `str \| None` | ERP 侧引用号 |
| `created_at` | `datetime` | 创建时间 |
| `updated_at` | `datetime` | 更新时间 |

### 2.4 任务和返回结果

#### `TaskRecord`

持久化的任务状态。

| 字段 | 类型 | 作用 |
|---|---|---|
| `task_id` | `str` | 任务 ID |
| `trace_id` | `str` | trace ID |
| `status` | `running \| completed \| failed` | 任务状态 |
| `input_payload` | `dict` | 原始输入 |
| `suggestion` | `PurchaseSuggestion \| None` | 校验后的建议 |
| `errors` | `list[ErrorInfo]` | 错误列表 |
| `warnings` | `list[str]` | 警告列表 |
| `created_at` | `datetime` | 创建时间 |
| `updated_at` | `datetime` | 更新时间 |

`to_result()` 将任务记录转换为对外结果。

#### `AnalysisResult`

分析接口返回结果，是 `TaskRecord` 的对外视图。

| 字段 | 类型 | 作用 |
|---|---|---|
| `task_id` | `str` | 任务 ID |
| `trace_id` | `str` | trace ID |
| `status` | `running \| completed \| failed` | 任务状态 |
| `suggestion` | `PurchaseSuggestion \| None` | 建议（如果有） |
| `errors` | `list[ErrorInfo]` | 错误列表 |
| `warnings` | `list[str]` | 警告列表 |

### 2.5 枚举和类型别名

| 名称 | 取值/作用 |
|---|---|
| `PolicyOutcome` | `allow`、`deny`、`need_approval` |
| `ChangeStatus` | `evaluating`、`pending_approval`、`queued`、`processing`、`succeeded`、`denied`、`rejected`、`timed_out`、`manual_review`、`failed` |
| `ApprovalStatus` | `pending`、`approved`、`rejected`、`timed_out` |
| `WriteStatus` | `succeeded`、`retryable_failure`、`conflict`、`timed_out`、`partial`、`permanent_failure` |
| `OutboxStatus` | `pending`、`processing`、`succeeded`、`manual_review` |
| `TaskStatus` | `running`、`completed`、`failed` |

## 3. 端口和数据对象：`src/agentos/ports/__init__.py`

端口定义“应用需要什么能力”，适配器负责具体实现。接口用 Python `Protocol` 表示。

### 3.1 端口消息对象

#### `ChatMessage`

| 字段 | 类型 | 作用 |
|---|---|---|
| `role` | `system \| user \| assistant` | 消息角色 |
| `content` | `str` | 消息内容 |

#### `ModelRequest`

| 字段 | 类型 | 作用 |
|---|---|---|
| `model_alias` | `str` | 应用逻辑别名 |
| `messages` | `list[ChatMessage]` | 对话消息 |
| `metadata` | `dict` | 任务、trace、证据等辅助信息 |

#### `ModelResponse`

| 字段 | 类型 | 作用 |
|---|---|---|
| `content` | `str` | 模型返回正文 |
| `model` | `str \| None` | 实际模型 ID |
| `usage` | `dict \| None` | token 使用量原始字典 |
| `reasoning` | `str \| None` | 可选的推理内容 |

#### `AuditEvent`

| 字段 | 类型 | 作用 |
|---|---|---|
| `event_id` | `str` | 审计事件 ID |
| `trace_id` | `str` | 关联 trace |
| `task_id` | `str` | 关联任务 |
| `event_type` | `str` | 事件类型 |
| `actor` | `str` | 操作者 |
| `payload` | `dict` | 业务事件载荷 |
| `created_at` | `datetime` | 创建时间 |

### 3.2 端口接口

| 接口 | 作用 | 方法 |
|---|---|---|
| `ModelGateway` | 模型调用端口 | `complete(request) -> ModelResponse` |
| `ProcurementToolGateway` | 只读采购工具端口 | `inventory(material_id)`、`contract(material_id)`、`budget(material_id)` |
| `EvidenceProvider` | 证据检索端口 | `retrieve(query, allowed_roles, as_of=None)` |
| `TaskStore` | 任务持久化端口 | `save(record)`、`get(task_id)` |
| `PolicyDecisionPoint` | 策略评估端口 | `evaluate(input_data) -> PolicyDecision` |
| `UserDirectory` | 服务端用户目录端口 | `get_user(user_id) -> User \| None` |
| `ErpGateway` | ERP 边界端口 | `get_purchase_request(id)`、`apply_change(change, idempotency_key)` |
| `ChangeStore` | 变更与 Outbox 持久化端口 | `save_change`、`get_change`、`get_change_by_idempotency`、`list_changes`、`list_active_changes_for_request`、`save_change_and_outbox`、`claim_due_outbox`、`get_outbox` |
| `AuditSink` | 业务审计写入端口 | `record(event)` |
| `TraceSink` | 技术 trace 端口 | `span(name, attributes)`、`current_trace_id()` |

### 3.3 端口到实现

| 端口 | 本地/离线实现 | 真实/替身实现 |
|---|---|---|
| `ModelGateway` | `FakeModel` | `HigressModelGateway` |
| `ProcurementToolGateway` | `JSONFileProcurementTools` | `McpProcurementToolGateway` |
| `EvidenceProvider` | `ChromaEvidenceProvider` | 当前未接 LlamaIndex |
| `TaskStore` | `SQLiteTaskStore` | — |
| `PolicyDecisionPoint` | `OpaPolicyDecisionPoint` | — |
| `UserDirectory` | `JSONUserDirectory` | — |
| `ErpGateway` | `FakeErpGateway` | — |
| `ChangeStore` | `SQLiteChangeStore` | — |
| `AuditSink` | `SQLiteAuditSink` | — |
| `TraceSink` | `OpenTelemetryTraceSink` | — |

## 4. 应用层

### 4.1 `AnalysisService`

`src/agentos/application/service.py`

只读分析的用例服务。

- 主要依赖：`ModelGateway`、`ProcurementToolGateway`、`EvidenceProvider`、`TaskStore`、`AuditSink`、`TraceSink`。
- 主要方法：`run(exception_payload, task_id=None, roles=None)`、`get_task(task_id)`。
- 持有：模型别名、任务存储、审计写入器、trace sink 和编译后的分析图。
- 不负责：变更、审批、ERP 写入。

### 4.2 `ChangeService`

`src/agentos/application/change_service.py`

唯一能创建和处理业务变更意图的服务。

- 主要依赖：`ChangeStore`、`TaskStore`、`UserDirectory`、`ErpGateway`、`ProcurementToolGateway`、`PolicyDecisionPoint`、`AuditSink`、`TraceSink`。
- 主要方法：
  - `submit_change(task_id, patch, actor_id)`
  - `decide_approval(change_id, actor_id, decision, reason)`
  - `expire_approvals()`
  - `process_outbox()`
  - `get_change(change_id)`、`list_changes(status=None)`
- 不负责：模型调用和只读证据检索。

### 4.3 状态图状态

#### `AnalysisState`

`src/agentos/application/graph.py`

| 字段 | 作用 |
|---|---|
| `task_id`、`trace_id` | 任务和 trace 关联 |
| `exception_raw`、`exception` | 原始/已校验异常 |
| `inventory`、`contract`、`budget` | 三个只读快照 |
| `evidence` | 已检索证据 |
| `caller_roles` | 调用者角色 |
| `suggestion` | 待返回的建议 |
| `status`、`errors`、`warnings` | 图执行状态和结果 |

#### `ChangeState`

`src/agentos/application/change_graph.py`

| 字段 | 作用 |
|---|---|
| `task_id`、`trace_id` | 任务和 trace 关联 |
| `change` | 当前变更单 |
| `actor_roles` | 服务端角色 |
| `duplicate_submission` | 是否重复提交 |
| `as_of` | 策略评估日期 |
| `policy_decision` | 策略结果 |
| `approval_decision` | 审批决定 |
| `status`、`errors` | 图执行状态和结果 |

### 4.4 运行时

#### `Runtime`

`src/agentos/runtime.py`

| 字段 | 类型 | 作用 |
|---|---|---|
| `settings` | `Settings` | 应用配置 |
| `model` | `ModelGateway` | 抽取、分析和摘要共用的模型网关 |
| `service` | `AnalysisService` | 只读分析服务 |
| `task_store` | `SQLiteTaskStore` | 任务存储 |
| `audit_sink` | `SQLiteAuditSink` | 审计存储 |
| `trace_sink` | `OpenTelemetryTraceSink` | trace/指标导出 |

#### `ChangeRuntime`

| 字段 | 类型 | 作用 |
|---|---|---|
| `settings` | `Settings` | 应用配置 |
| `change_service` | `ChangeService` | 变更服务 |
| `task_store` | `SQLiteTaskStore` | 任务存储 |
| `change_store` | `SQLiteChangeStore` | 变更和 Outbox 存储 |
| `audit_sink` | `SQLiteAuditSink` | 审计存储 |
| `trace_sink` | `OpenTelemetryTraceSink` | trace/指标导出 |
| `erp` | `FakeErpGateway` | fake ERP |
| `_checkpointer_conn` | `sqlite3.Connection` | 审批图 SQLite checkpointer 连接 |

### 4.5 自然语言输入和输出

#### `InputExtractionService`

`src/agentos/application/input_extraction.py`

把自然语言抽取为 `ProcurementExceptionDraft`。

- 依赖：`ModelGateway`、逻辑模型别名、可选 `TraceSink`；
- 方法：`extract(raw_text) -> InputExtractionResult`；
- 只调用模型抽取事实，不生成采购建议、不执行写入；
- 模型返回的 `description` 会被原始自然语言覆盖，`exception_id` 由系统生成；
- 缺失字段和追问会返回给 UI。

#### `InputExtractionResult`

| 字段 | 作用 |
|---|---|
| `raw_text` | 原始自然语言 |
| `exception_id` | 系统生成的异常单 ID |
| `draft` | `ProcurementExceptionDraft` |
| `missing_fields` | 需要用户补全的必填字段 |
| `clarifying_questions` | 需要确认的问题 |
| `model`、`usage` | 模型和调用统计 |

#### `NarrationService`

`src/agentos/application/narration.py`

把已经校验的 `PurchaseSuggestion` 渲染成自然语言摘要。

- 依赖：`ModelGateway`、逻辑模型别名、可选 `TraceSink`；
- 方法：`render(task) -> NarrationResult`；
- 只读取 TaskRecord 中已有建议，不新增业务事实；
- 没有建议时抛出 `SuggestionUnavailableError`。

#### `NarrationResult`

| 字段 | 作用 |
|---|---|
| `task_id` | 关联任务 |
| `narrative` | 自然语言摘要 |
| `model`、`usage` | 模型和调用统计 |

## 5. 适配器层

| 类/组件 | 实现的端口或职责 | 关键能力 |
|---|---|---|
| `JSONFileProcurementTools` | `ProcurementToolGateway` | 从 `data/fake/*.json` 读取库存、合同、预算 |
| `LocalHashingEmbedder` | 内部向量器 | 确定性字符/词元哈希向量 |
| `ChromaEvidenceProvider` | `EvidenceProvider` | 本地 Chroma 索引、角色/有效期/版本过滤、证据定位 |
| `FakeModel` | `ModelGateway` | 离线测试的固定建议 |
| `HigressModelGateway` | `ModelGateway` | OpenAI 兼容调用、模型别名、usage/reasoning、超时/重试 |
| `JSONModelProfileRegistry` | 内部配置注册表 | 逻辑别名到主/备模型的能力和 fallback 校验 |
| `OpaPolicyDecisionPoint` | `PolicyDecisionPoint` | 调 OPA CLI 评估 Rego，默认拒绝 |
| `JSONUserDirectory` | `UserDirectory` | 服务端用户角色表 |
| `SQLiteTaskStore` | `TaskStore` | 任务持久化 |
| `SQLiteChangeStore` | `ChangeStore` | 变更、审批、Outbox 持久化与 claim |
| `SQLiteAuditSink` | `AuditSink` | 只追加审计 |
| `FakeErpGateway` | `ErpGateway` | fake ERP、幂等、版本检查、故障注入 |
| `McpProcurementToolGateway` | `ProcurementToolGateway` | 通过 SSE 调 Higress MCP 只读工具 |
| `BaggageSpanProcessor` | OTel span processor | 传播 trace 级 baggage |
| `SpanMetricsProcessor` | OTel span processor | 派生 span 数量、时延、token 指标 |
| `OpenTelemetryTraceSink` | `TraceSink` | OTel trace/指标导出、OTLP/Langfuse、flush/shutdown |

### `Settings`

`src/agentos/config.py`

`Settings` 从 `.env` 读取配置；provider key 不放在这里，只保存访问 Higress 的凭证。

| 字段 | 作用 |
|---|---|
| `model_backend` | 模型实现：`fake` 或 `higress` |
| `model_alias` | 应用使用的逻辑模型别名 |
| `model_profiles_path` | 主/备模型能力配置文件 |
| `model_min_context_tokens` | 模型必须满足的最低上下文窗口 |
| `model_fallback_required` | 是否要求存在 fallback 模型 |
| `graph_max_steps` | LangGraph 最大步数 |
| `model_max_total_tokens` | 单任务总 token 预算 |
| `model_max_output_tokens` | 单次模型输出 token 上限 |
| `model_max_retries` | 模型调用重试次数 |
| `higress_base_url` | Higress OpenAI 兼容接口地址 |
| `higress_api_key` | 访问 Higress 的网关凭证（不是 provider key） |
| `higress_timeout_seconds` | 模型请求超时 |
| `agentos_db_path` | 任务与审计的 SQLite 数据库 |
| `agentos_data_dir` | fake 数据目录 |
| `tool_backend` | 工具实现：`local` 或 `mcp` |
| `mcp_server_url` | Higress MCP SSE 地址 |
| `mcp_timeout_seconds` | MCP 工具调用超时 |
| `agentos_evidence_path` | 证据文档 JSON |
| `evidence_top_k` | 每次检索返回的最多证据数 |
| `evidence_min_similarity` | 证据相似度阈值 |
| `otel_console_export` | 是否将 trace 输出到控制台 |
| `otel_otlp_export` | 是否启用 OTLP trace 导出 |
| `otel_service_name` | OTel `service.name` |
| `otel_environment` | 环境名 |
| `otel_exporter_otlp_endpoint` | 通用 OTLP endpoint |
| `otel_exporter_otlp_traces_endpoint` | traces 专用 OTLP endpoint |
| `otel_exporter_otlp_headers` | 通用 OTLP 请求头 |
| `otel_metrics_console_export` | 是否将指标输出到控制台 |
| `otel_capture_content` | 是否捕获 prompt、证据和工具内容 |
| `langfuse_host` / `langfuse_base_url` | Langfuse 地址（两种命名任选其一） |
| `langfuse_public_key` | 当前约定下放项目 ID；旧式 `pk-lf-` key 则不是项目 ID |
| `langfuse_secret_key` | Langfuse secret key |
| `langfuse_project_id` | 可选显式项目 ID |
| `agentos_users_path` | 服务端用户角色表 |
| `fake_erp_db_path` | fake ERP 的 SQLite 数据库 |
| `fake_erp_requests_path` | fake ERP 初始采购申请 |
| `policy_dir` | Rego 策略目录 |
| `opa_path` | OPA 可执行文件路径 |
| `opa_timeout_seconds` | OPA 调用超时 |
| `approval_timeout_seconds` | 审批等待超时 |
| `outbox_max_attempts` | Outbox 最大尝试次数 |
| `outbox_backoff_seconds` | Outbox 重试退避秒数 |
| `outbox_lease_seconds` | Outbox claim 租约秒数 |
| `outbox_batch_size` | 单次处理 Outbox 的批量大小 |

## 6. 错误类型

`src/agentos/errors.py`

| 类 | 作用 |
|---|---|
| `AgentOSError` | 所有业务错误的基类；保存错误码、消息和 details |
| `ConfigurationError` | 配置错误 |
| `ToolError` | 工具错误基类 |
| `ToolUnavailableError` | 工具不可用 |
| `ToolDataMissingError` | 工具数据缺失 |
| `ToolDataInvalidError` | 工具数据非法 |
| `ModelError` | 模型错误基类 |
| `ModelInvocationError` | 模型调用失败 |
| `ModelOutputValidationError` | 模型输出校验失败 |
| `ModelCapabilityError` | 模型能力不满足要求 |
| `BudgetExceededError` | 预算/步数/token 等预算超限 |
| `EvidenceError` | 证据错误基类 |
| `EvidenceUnavailableError` | 证据服务不可用 |
| `EvidenceDataInvalidError` | 证据数据非法 |
| `AuthorizationError` | 操作者无权执行 |
| `PolicyEvaluationError` | 策略评估失败 |
| `ChangeNotFoundError` | 变更单不存在 |
| `ChangeStateError` | 变更状态不允许当前操作 |
| `PurchaseRequestNotFoundError` | 采购申请不存在 |
| `OutboxError` | Outbox 错误 |
| `TaskNotFoundError` | 任务不存在 |
| `SuggestionUnavailableError` | 当前任务没有可用建议 |

## 7. 业务入口和外部接口

- CLI：`run`、`show`、`submit-change`、`approve-change`、`reject-change`、`expire-approvals`、`process-outbox`、`show-change`、`list-changes`、`serve-tools`。
- FastAPI 只读端点：`/health`、`/tools/inventory`、`/tools/contract`、`/tools/budget`。
- MCP 只读工具：`inventory`、`contract`、`budget`。
- 写入入口只有应用侧 `ChangeService`；模型和 MCP 没有写回或审批工具。

## 8. Run Lab UI 扩展

新增页面和 API 只用于展示分析过程，不改变业务服务：

- UI 应用：[ui_app.py](../../src/agentos/api/ui_app.py)
- 运行事件：[run_events.py](../../src/agentos/application/run_events.py)
- UI 读模型：[run_view.py](../../src/agentos/application/run_view.py)
- 静态页面：[index.html](../../src/agentos/static/index.html)、[app.js](../../src/agentos/static/app.js)、[styles.css](../../src/agentos/static/styles.css)

### `RunEvent`

一次分析运行中的步骤事件。

| 字段 | 作用 |
|---|---|
| `task_id`、`trace_id` | 关联任务和 trace |
| `step` | 步骤 ID |
| `label` | 页面显示名称 |
| `status` | `completed` 或 `failed` |
| `function` | 对应文件/函数 |
| `at` | 事件时间 |
| `duration_ms` | 步骤耗时（可选） |
| `input`、`output` | 步骤数据（可被 `include_content` 隐藏） |
| `error` | 失败详情 |

### `RunEventSink`

事件写入端口，只有 `record(event)` 方法。

### `InMemoryRunEventCollector`

实现 `RunEventSink`，在内存中保存当前运行的 `RunEvent`；提供 `record(event)` 和 `events()`。

### `RunStepView`

| 字段 | 作用 |
|---|---|
| `step`、`label` | 步骤 ID 和名称 |
| `status` | `completed`、`failed`、`skipped`、`unknown` |
| `function` | 对应函数 |
| `at`、`duration_ms` | 时间和耗时 |
| `input`、`output`、`error` | 步骤详情 |

`skipped` 表示本次运行没有执行到该步骤；`unknown` 表示刷新后从 AuditEvent 重建时缺少该步骤的完整记录。

### `RunArtifacts`

UI 展示的中间数据：

`raw_exception`、`validated_exception`、`inventory`、`contract`、`budget`、`evidence`、`model_request`、`model_response`、`suggestion`、`audit_events`。

### `AnalysisRunView`

| 字段 | 作用 |
|---|---|
| `task_id`、`trace_id` | 关联标识 |
| `status` | 任务状态 |
| `steps` | 8 个步骤的时间线 |
| `result` | `AnalysisResult` |
| `artifacts` | 中间数据 |
| `timeline_source` | `run_events`（当前运行）或 `audit_events`（刷新回退） |
| `trace_url` | 可选 Langfuse trace 链接 |

### `AnalysisRunRequest`

| 字段 | 作用 |
|---|---|
| `exception` | 原始异常 JSON，交给分析图内部校验 |
| `roles` | 调用者角色 |
| `model_backend` | `fake`、`higress` 或 `null` |
| `include_content` | 是否收集步骤输入输出和模型内容 |

### `SampleCase`

默认示例：`id`、`category`、`title`、`description`、`exception`、`roles`、`expected`。

### `InputExtractionRequest`

| 字段 | 作用 |
|---|---|
| `text` | 原始自然语言 |
| `model_backend` | `fake`、`higress` 或 `null`；当前只允许 Higress 执行抽取 |

### `NarrativeRequest`

| 字段 | 作用 |
|---|---|
| `model_backend` | `fake`、`higress` 或 `null`；当前只允许 Higress 生成摘要 |

## 9. 推荐阅读顺序

1. [contracts.py](../../src/agentos/domain/contracts.py)：先看业务对象和字段。
2. [ports/__init__.py](../../src/agentos/ports/__init__.py)：看系统需要的能力边界。
3. [graph.py](../../src/agentos/application/graph.py)：看只读分析如何编排。
4. [change_service.py](../../src/agentos/application/change_service.py)、[change_graph.py](../../src/agentos/application/change_graph.py)：看受治理变更。
5. [runtime.py](../../src/agentos/runtime.py)：看依赖如何装配。
6. 各 `adapters/*.py`：看具体实现。