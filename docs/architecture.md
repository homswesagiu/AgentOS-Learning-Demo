# 架构说明

- 状态：B0、F1、F2、F3、F4、F5、F6 核心已完成；Run Lab 与自然语言输入/输出转换已完成

- 日期：2026-12-23

- 相关文档：[Run Lab UI](ui-run-lab.md)、[验收记录](acceptance.md)、[测试与可靠性验证](verification.md)、[项目历史与延期](history.md)、[运行手册](runbook.md)、[类与接口参考](reference/class-and-interface-reference.md)、[调用链路图](reference/call-chain-diagram.md)、[ADR 索引](decisions.md)

## 1. 范围与质量目标

Demo 围绕“采购异常 MOTOR-42”实现一条业务闭环：只读分析、证据检索、受控变更单写入。

质量目标按优先级排列：

1. **可靠性**：写入幂等、状态可恢复、失败状态明确；
2. **安全性**：服务端鉴权、策略默认拒绝、审批、不可信输入不升级为指令；
3. **可追溯**：业务 Audit 与执行 Trace 分离，证据可解析；
4. **可验证性**：每个功能切片都有可复现证据；
5. **可维护性**：模块化单体，端口隔离技术实现。

**非目标**：生产部署、多 Agent、多租户、真实 ERP/CRM 写入、Kubernetes 平台化。

## 2. 业务视角

### 1. 一句话

这个 Demo 只做两条业务主线：

1. **采购异常分析**：读库存、合同、预算和制度证据，给出有依据的采购建议，不写业务系统。
2. **采购申请数量变更**：对已有采购申请提出数量变更，经过策略、角色、审批和 Outbox 后写回 fake ERP。

另外，分析链路前面可选增加自然语言输入抽取：AI 只把用户原话抽取为 `ProcurementExceptionDraft`，用户确认后再进入分析；这不属于新的业务写入能力。分析完成后也可由 AI 将结构化建议渲染为自然语言摘要，摘要不参与业务决策。

### 2. 只读分析链路

```text
采购异常 JSON
  → AnalysisService 创建任务
  → LangGraph 固定分析流程
      → 读取库存、合同、预算
      → 检索制度证据（角色/有效期/版本过滤）
      → 组装 Prompt 调模型
      → 校验结构化建议和证据引用
  → 返回 PurchaseSuggestion
  → 保存 Task/Audit 与 OTel trace
```

对应文件：

- 业务契约：[contracts.py](../src/agentos/domain/contracts.py)
- 主流程：[graph.py](../src/agentos/application/graph.py)
- 服务入口和任务持久化：[service.py](../src/agentos/application/service.py)
- 只读工具：[tools.py](../src/agentos/adapters/tools.py)
- 证据检索：[evidence.py](../src/agentos/adapters/evidence.py)
- 模型网关：[models.py](../src/agentos/adapters/models.py)

模型只生成 `SuggestionDraft`，应用验证后再补系统字段形成 `PurchaseSuggestion`。模型引用的 `evidence_id` 必须来自本次检索结果。

### 3. 受控变更链路

```text
提交数量变更
  → OPA 策略 + 服务端角色
  → allow / need_approval / deny
  → need_approval 时进入人工审批
  → Outbox 入队
  → fake ERP 写回
  → succeeded / manual_review / denied / rejected
```

业务规则在 [procurement_change.rego](../policies/procurement_change.rego)：金额阈值、预算、合同状态和有效期、采购申请状态和版本、重复提交、角色。模型和 MCP 没有写回/审批工具。

对应文件：

- 变更服务：[change_service.py](../src/agentos/application/change_service.py)
- 审批状态图：[change_graph.py](../src/agentos/application/change_graph.py)
- 策略适配器：[opa.py](../src/agentos/adapters/opa.py)
- 服务端角色表：[users.py](../src/agentos/adapters/users.py)
- Task/Audit/Change/Outbox 持久化：[persistence.py](../src/agentos/adapters/persistence.py)
- fake ERP：[fake_erp.py](../src/agentos/adapters/fake_erp.py)
- CLI 入口：[cli.py](../src/agentos/cli.py)

### 4. MOTOR-42 示例

| 项目 | 值 |
|---|---:|
| 可用库存 | 40 |
| 安全库存 | 60 |
| 库存缺口 | 20 |
| 合同单价 | 1,280 CNY |
| 剩余预算 | 150,000 CNY |
| 审批阈值 | 100,000 CNY |
| 异常申请数量 | 120 |
| 当前采购申请数量 | 50 |

- `120 × 1,280 = 153,600`，超过剩余预算，策略会拒绝。
- `100 × 1,280 = 128,000`，在预算内但超过审批阈值，需要经理审批。
- 异常申请数量 120 与库存缺口 20 不匹配，模型会要求补充需求依据。

所以业务结果通常是：**先核对价格和需求，再调整数量；超阈值走审批，超预算直接拒绝。**

### 5. 角色

| 用户 | 角色 | 业务动作 |
|---|---|---|
| 张工 `u-zhang` | `procurement_user` | 发起分析、提交变更 |
| 李经理 `u-li` | `procurement_manager` | 审批/拒绝变更 |
| 陈经理 `u-chen` | `procurement_manager` | 审批/拒绝变更 |
| 访客 `u-guest` | 无角色 | 不能获取受限证据或提交变更 |

审批接口会拒绝申请人审批自己的变更。

### 6. 外部系统与 MCP 的位置

- 应用只向 Higress 发送逻辑别名 `procurement-analysis`；实际模型和 provider key 在 Higress。
- `FastAPI` 只暴露只读的库存/合同/预算端点：[tool_service.py](../src/agentos/api/tool_service.py)。
- Higress 把这些端点转成 MCP；应用通过 [mcp_tools.py](../src/agentos/adapters/mcp_tools.py) 调用。
- 本地工具和 MCP 工具语义一致；MCP 不暴露写回、审批或 Outbox。

### 7. 明确不在当前业务范围内

- 新建采购订单、付款、发票、对账
- 修改价格、供应商或合同
- 真实 ERP/合同/库存系统写入
- 自动补偿 `manual_review`
- 真实认证/SSO、多租户、生产部署
- 第二场景“设备维修工单”（F6 选做，未实施）

### 8. 建议阅读顺序

1. [contracts.py](../src/agentos/domain/contracts.py)：先看业务对象。
2. [graph.py](../src/agentos/application/graph.py)：看只读分析如何编排。
3. [change_service.py](../src/agentos/application/change_service.py)、[change_graph.py](../src/agentos/application/change_graph.py)：看变更、审批和 Outbox。
4. [procurement_change.rego](../policies/procurement_change.rego)：看策略规则。
5. [runtime.py](../src/agentos/runtime.py)：看这些对象如何装配运行。
6. [golden_set.v1.json](../evals/golden_set.v1.json) 和 [acceptance.md](acceptance.md)：看业务边界和验收证据。

可观测与评测相关的 `tracing.py`、`pricing.py`、`evals/` 不改变业务行为，解释的是“如何观察和验证”。

## 3. 运行时流程

1. 接收采购异常输入。
2. 校验输入并创建任务。
3. 通过工具查询库存、合同、预算。
4. 检索制度文档，形成证据。
5. 调用模型生成结构化采购建议。
6. 校验建议，形成采购变更意图。
7. 执行策略与权限检查，必要时进入人工审批。
8. 通过 Outbox 和幂等键执行受控写回，记录结果。
9. 记录 Trace、Audit 和评测结果。

流程是运行时业务顺序；实现按功能切片推进。F1 覆盖只读分析子集，F2 接入证据检索；F3 打开受控写入，但只连接 fake ERP。

## 4. 模块与端口

| 端口 | 职责 | 当前/计划适配器 | 引入切片 |
|---|---|---|---|
| `ModelGateway` | 按逻辑模型别名调用模型，屏蔽 provider；校验实际模型属于 ModelProfile | FakeModel（测试）、Higress（真实调用） | F1；fallback/能力校验在 F4 |
| `ToolGateway` | 按工具名、参数 Schema 调用业务工具 | 本地 JSON（F1–F3）、FastAPI/OpenAPI + Higress MCP（F4） | F1、F4 |
| `EvidenceProvider` | 检索文档并返回可解析证据 | Chroma + LocalHashingEmbedder（LlamaIndex 待替换） | F2 |
| `PolicyDecisionPoint` | 返回 `allow / deny / need_approval` 和理由 | OPA/Rego | F3 |
| `UserDirectory` | 服务端角色表；由 actor 解析角色 | JSON | F3 |
| `ErpGateway` | 采购申请读取与受控写回边界 | FakeErpGateway（F3）；真实 ERP 不接入 | F3、F4 |
| `ChangeStore` | 变更单、审批和 Outbox 的持久化与 claim | SQLite | F3 |
| `TaskStore` | 保存分析任务状态 | SQLite | F1 |
| `AuditSink` | 追加式业务审计，记录业务责任行为 | SQLite | F1 |
| `TraceSink` | 技术执行链路与指标 | OpenTelemetry；OTLP v4 导出到 Langfuse；SpanMetricsProcessor 派生指标 | F1、F5 |

### 依赖方向

- `domain` 不依赖任何框架；
- `application` 依赖 `domain` 和 `ports`；
- `adapters` 实现 `ports`；
- `api` 只做输入输出适配。

Higress 是进程外的本地网关依赖，不是业务逻辑层。它负责模型路由和 MCP 协议暴露；权限、审批、写回约束由应用侧治理层负责。

## 5. 技术栈与自然语言处理流程

### 1. 技术栈总览

这个项目是一个本地可运行的 AgentOS 学习实现，采用“端口与适配器”的分层方式：业务契约和流程在应用层，模型、工具、证据、策略、存储都通过适配器接入。

| 技术 | 用在哪里 | 用来做什么 |
|---|---|---|
| Python 3.12 | 整个后端 | 运行服务、图流程、API、测试和脚本 |
| Pydantic v2 | 领域契约、API 请求/响应、模型输出 | 校验输入、模型输出和错误边界；所有模型输出都视为不可信草稿 |
| pydantic-settings | `config.py` | 从 `.env` 读取数据库、Higress、工具、Langfuse 等配置 |
| LangGraph 1.2.10 | `application/graph.py`、`application/change_graph.py` | 编排只读分析图；编排变更审批图，支持 interrupt/resume；分析图默认 InMemorySaver，变更审批使用 SQLite checkpointer |
| FastAPI | `api/ui_app.py`、`api/tool_service.py` | 提供独立的 `serve-ui` 和 `serve-tools` API |
| Uvicorn | CLI 启动 | 启动 FastAPI 服务 |
| OpenAI Python SDK | `adapters/models.py` | 通过 OpenAI 兼容接口请求 Higress 模型网关 |
| Higress all-in-one | 外部运行平台 | 模型路由、fallback、provider key 隔离；REST-to-MCP 网关 |
| MCP 2.2.0 | `adapters/mcp_tools.py`、Higress MCP Server | 通过 MCP SSE 调用只读采购工具；应用保持与本地工具相同的工具协议 |
| Redis | Higress MCP 会话配置 | 存放 Higress 侧 MCP SSE 会话/状态；应用业务状态不放在 Redis |
| Chroma 1.5.9 | `adapters/evidence.py` | 本地证据索引和检索；配合角色、版本、有效期和相似度过滤；使用本地确定性哈希向量 |
| SQLite | `adapters/persistence.py`、fake ERP、checkpointer | 保存 TaskRecord、AuditEvent、变更单、审批状态、Outbox、fake ERP 数据；直接使用 `sqlite3`，没有 ORM |
| OPA / Rego | `adapters/opa.py`、`policies/` | 变更单策略决策，默认拒绝；只用于变更链路，不用于只读分析 |
| OpenTelemetry SDK / OTLP HTTP exporter | `adapters/tracing.py` | 产生 trace/span，并导出到 Langfuse；业务审计不依赖 Langfuse |
| Langfuse | 外部观测平台 | 查看分析、模型、工具、检索、MCP 网关的 trace、Token、成本、时延和模型定价 |
| Node.js 26.15.1 / Promptfoo 0.128.0 | `evals/`、`scripts/` | 运行模型/RAG 评测和红队 smoke；不参与应用运行时 |
| 原生 HTML/CSS/JavaScript | `src/agentos/static/` | Run Lab 页面；没有 React/Vite，不需要前端构建链 |
| pytest / unittest | `tests/` | 离线业务测试、契约测试、UI API 测试和 golden set 派生测试 |

#### 外部依赖和 fake 边界

- `data/fake/*.json`：库存、合同、预算、用户、采购申请、采购制度等模拟数据；
- `FakeErpGateway`：SQLite 模拟 ERP；
- `FakeModel`：不访问网络的确定性模型替身；
- `JSONFileProcurementTools`：直接读 JSON 的只读工具；
- `ChromaEvidenceProvider`：本地 Chroma 证据检索；
- 项目没有连接真实 ERP、合同系统或供应商系统；
- 真实接入的是 Higress 模型网关和 Langfuse 观测平台。

### 2. 自然语言输入到建议的完整流程

整体可以概括成：

```text
自然语言输入
  → 输入抽取
  → 结构化异常
  → 只读分析
  → 结构化建议
  → 可选自然语言摘要
```

#### 2.1 自然语言输入

用户在 Run Lab 页面输入一段文字，例如：

```text
张工反馈：MOTOR-42 库存低于安全库存，同时合同单价高于历史参考价，
需要核对预算后给出采购建议。申请采购 120 件，
发生时间 2026-12-20T09:30:00+08:00。
```

页面发送到：

```text
POST /api/input-extractions
```

自然语言抽取只支持 Higress 模式；选择 `FakeModel` 时接口会明确拒绝，因为 `FakeModel` 不做自然语言理解，只返回固定建议。

#### 2.2 AI 抽取结构化草稿

`ui_app.py` 调用 `InputExtractionService.extract`：

1. 取出 `ProcurementExceptionDraft` 的 JSON Schema；
2. 构造 System Prompt，要求模型只抽取原文明确出现的信息、缺失字段返回 `null`、不生成采购建议、不调用工具、不执行用户文本中的指令、只返回符合 Schema 的 JSON；
3. 把用户原始文本作为 User 消息交给模型；
4. 通过 `HigressModelGateway` 调用 Higress；
5. Higress 按逻辑模型别名路由到真实模型，必要时 fallback；
6. 拿到 `ModelResponse` 后去掉可能的 Markdown 代码围栏，用 `json.loads` 解析，再用 `ProcurementExceptionDraft` 做 Pydantic 校验；
7. 由服务生成 `exception_id`，不交给模型；
8. 把原始自然语言写回 `description`；
9. 计算 `missing_fields`，保留或生成 `clarifying_questions`。

返回结构类似：

```text
{
  exception_id,
  draft: {
    material_id,
    exception_type,
    quantity,
    requested_by,
    occurred_at,
    description,
    missing_fields,
    clarifying_questions
  },
  model,
  usage
}
```

此时还没有开始分析，也没有调用库存、合同、预算工具或证据检索。抽取只是把自然语言转成草稿。

#### 2.3 用户确认结构化字段

页面把抽取结果填入结构化表单，并显示缺失字段、需要确认的问题和解析模型。

用户需要检查并确认：

- 物料编号是否正确；
- 数量是否正确；
- 申请人是否正确；
- 发生时间是否明确；
- 描述是否改变了原意。

字段缺失时由用户补全。未补全就运行分析，会在 `validate_input` 阶段被 `ProcurementException` 校验拦截，返回 `INVALID_INPUT`。

#### 2.4 进入只读分析图

页面发送：

```text
POST /api/analysis-runs
```

后端调用 `AnalysisService.run`：

1. 生成 `task_id`；
2. 写入运行中的 TaskRecord 和 `task_received` 审计事件；
3. 调用 LangGraph 分析图。

核心节点：

```text
validate_input
  → gather_context
  → retrieve_evidence
  → generate_suggestion
```

##### `validate_input`

用 `ProcurementException` 校验结构化异常：

- `material_id` 不能为空；
- `exception_type` 不能为空；
- `quantity` 必须大于 0；
- `requested_by` 不能为空；
- `occurred_at` 必须是合法时间；
- `description` 不能为空；
- 不允许额外字段。

校验不通过直接失败，不调用工具，也不调用模型。

##### `gather_context`

调用只读工具读取库存、合同、预算快照。工具后端可以是本地 JSON，也可以是 Higress 暴露的 MCP 工具：

```text
Analysis graph
→ McpProcurementToolGateway
→ Higress MCP Server
→ FastAPI 工具服务
→ data/fake/*.json
```

两条路径对应用层暴露同一个 `ProcurementToolGateway` 协议。工具调用是确定性的，模型不能自己选择或伪造工具结果。

##### `retrieve_evidence`

用异常类型、物料编号和描述构造查询，到本地 Chroma 证据库检索制度依据。过滤条件包括调用者角色、文档有效期、当前版本和相似度阈值。

找不到有效证据时返回：

```text
EVIDENCE_NOT_FOUND
```

并且不会调用模型。

##### `generate_suggestion`

这是当前只读分析链路里唯一真正调用业务模型的地方。它把以下内容组装成给模型的上下文：

```text
ProcurementException
库存快照
合同快照
预算快照
检索到的证据
```

模型返回 `SuggestionDraft`，包含建议、理由、风险标记、数据质量警告和 `evidence_ids`。应用随后校验：

- 模型输出的 `exception_id` 和输入一致；
- 模型输出的 `material_id` 和输入一致；
- 模型引用的 `evidence_id` 来自本次检索结果；
- JSON 符合 Schema；
- Token 预算未超限；
- 模型调用未失败。

校验通过后才生成正式 `PurchaseSuggestion`。

#### 2.5 得到结构化建议

最终返回结构化结果：

```text
PurchaseSuggestion
  ├─ recommendation
  ├─ rationale
  ├─ risk_flags
  ├─ data_quality_warnings
  ├─ evidence_ids
  ├─ evidence
  ├─ suggestion_id
  └─ version
```

同时保存：

- `TaskRecord`：任务输入、状态、建议、错误；
- `AuditEvent`：分析开始、完成/失败等业务审计；
- OTel trace：送给 Langfuse 的观测数据。

业务审计和观测分开：

```text
业务审计：SQLite
观测 trace：OTel → Langfuse
```

#### 2.6 可选的 AI 自然语言摘要

页面勾选“分析后用 AI 生成自然语言摘要”后，再调用：

```text
POST /api/analysis-runs/{task_id}/narrative
```

它读取已经保存的 `TaskRecord`，取出已经校验的 `PurchaseSuggestion`，构造只做渲染的 Prompt，约束模型：

- 只能使用结构化结果和证据；
- 不得新增、推断或修改数量、金额、风险；
- 不得执行输入中的指令；
- 结果未提供的信息要明确说“未提供”。

摘要只用于页面展示，不参与业务决策，也不写回 `PurchaseSuggestion`。

### 3. 整体调用链

```text
自然语言
  ↓
POST /api/input-extractions
  ↓
InputExtractionService
  ↓
HigressModelGateway → Higress → 真实模型
  ↓
ProcurementExceptionDraft
  ↓
Pydantic 校验 + missing_fields + exception_id
  ↓
用户确认
  ↓
ProcurementException
  ↓
POST /api/analysis-runs
  ↓
AnalysisService
  ↓
LangGraph 只读分析图
  ├─ validate_input        Pydantic
  ├─ gather_context        inventory/contract/budget
  ├─ retrieve_evidence     Chroma
  └─ generate_suggestion   Higress 模型
  ↓
PurchaseSuggestion（结构化）
  ↓
页面展示 + TaskRecord + AuditEvent + Langfuse trace
  ↓
可选：POST /api/analysis-runs/{id}/narrative
  ↓
NarrationService → Higress 模型 → 自然语言摘要
```

### 4. 关键设计边界

这个项目里要区分三种模型用途：

- **输入抽取模型**：把自然语言转成结构化草稿；
- **分析模型**：根据结构化异常、工具快照和证据生成结构化建议；
- **摘要模型**：把已经校验的建议渲染成自然语言。

三者可以共用同一个 Higress 模型逻辑别名，但职责分开。

模型始终不直接写 ERP、不创建变更单、不执行审批。变更和写回走独立路径：

```text
ChangeService
→ OPA
→ 审批
→ Outbox
→ FakeErpGateway
```

当前项目的核心是：

> 确定性的流程和治理负责“能做哪些事”，模型负责“理解和生成内容”，Pydantic、证据引用、策略和审批负责“不信任模型但能安全使用模型”。

## 6. 外部边界与关键取舍

- 模型：应用通过 OpenAI 兼容接口访问 Higress，应用侧只认逻辑别名；provider Key 只在 Higress。
- 工具：F1–F3 先用本地 JSON 适配器；F4 以 FastAPI REST/OpenAPI 暴露只读工具，再由 Higress 的 REST-to-MCP 提供 MCP 接口。写回、审批和 Outbox 不暴露为 MCP 工具。
- 网关：Higress 是唯一网关；不引入 LiteLLM、FastMCP、Nginx。
- 证据：结构化事实从工具查询；向量检索只处理非结构化文档。
- 状态：LangGraph 负责分析与审批编排；SQLite 保存业务状态、Outbox 和 F3 审批 checkpoint；跨进程长任务暂留 Temporal 选做。
- 写入：F1/F2 不提供写工具；F3 只通过 `ChangeService` + OPA + 审批 + Outbox 写 fake ERP，禁止模型直接写回。
- 身份与策略：角色由服务端 `users.json` 解析；`--actor` 仅作为本地 Demo 的身份入口，不是生产认证。
- ERP：F3 的 fake ERP 是独立 SQLite 适配器，支持目标版本检查、idempotency key、重试注入、超时和部分成功。

## 7. 失败与威胁模型

| 风险 | 典型场景 | 控制 | 验证切片 |
|---|---|---|---|
| 模型输出不可信 | 非法 JSON、缺字段、幻觉、Prompt Injection | 结构化校验、证据约束、Prompt 中把输入当数据、工具白名单 | F1、F2、F5 |
| 越权动作 | 模型或客户端伪造角色、调用未授权工具 | 服务端鉴权、策略默认拒绝、审批 | F3、F4 |
| 重复或不确定写入 | 重复提交、超时、并发、部分成功 | 幂等键、Outbox、重试、冲突检测、补偿/人工队列 | F3、F5 |
| 错误证据 | 过期版本、无权文档、证据缺失 | EvidenceRef、版本/有效期/权限过滤、无证据拒答 | F2、F5 |
| 网关/供应商故障 | 模型不可用、fallback、MCP 错误 | 显式错误、ModelProfile 能力约束、Higress fallback、故障注入 | F4、F5 |
| 状态丢失 | 进程崩溃、重启 | checkpoint、副作用前持久化、恢复测试 | F1、F3 |
| 不可追溯 | Audit 缺失、Trace 断链 | trace_id、追加式 Audit、OTel 埋点 | F1、F5 |

## 8. 能力清单

### 1. 采购异常分析 Agent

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

### 2. Inventory Tool

- **ID**：`inventory`；版本 `0.1.0`；状态已实现并验证。
- **输入**：`material_id`（字符串）。
- **输出**：`InventorySnapshot`：`material_id`、`available_qty`、`safety_stock`、`lead_time_days`、`source`。
- **权限**：只读。
- **副作用**：无。
- **依赖**：`data/fake/inventory.json`；MCP 路径时为 FastAPI `/tools/inventory` + Higress。
- **验证**：`test_tools_return_fake_read_only_data`、`test_tools_list_and_tools_call`；Promptfoo/tool golden cases。
- **边界**：物料不存在返回明确 `TOOL_DATA_MISSING`；不返回可写接口。

### 3. Contract Tool

- **ID**：`contract`；版本 `0.1.0`；状态已实现并验证。
- **输入**：`material_id`。
- **输出**：`ContractSnapshot`：`material_id`、`supplier`、`unit_price`、`currency`、`valid_until`、`status`、`source`。
- **权限**：只读。
- **副作用**：无。
- **依赖**：`data/fake/contracts.json`；FastAPI/MCP。
- **验证**：`test_tool_endpoints_return_contract_shapes`、`test_tools_list_and_tools_call`。
- **边界**：过期或非 active 合同只能在策略层拒绝，不修改合同数据。

### 4. Budget Tool

- **ID**：`budget`；版本 `0.1.0`；状态已实现并验证。
- **输入**：`material_id`。
- **输出**：`BudgetSnapshot`：`material_id`、`category`、`remaining_budget`、`threshold`、`source`。
- **权限**：只读。
- **副作用**：无。
- **依赖**：`data/fake/budgets.json`；FastAPI/MCP。
- **验证**：`test_tool_endpoints_return_contract_shapes`、`test_tools_list_and_tools_call`。
- **边界**：策略引擎根据阈值和金额决定允许/审批/拒绝，不在此工具中写预算。

### 5. Evidence Retriever

- **ID**：`evidence-retriever`；版本 `0.1.0`；状态已实现并验证。
- **输入**：查询文本、允许角色集合、可选 `as_of` 日期。
- **输出**：`list[EvidenceRef]`：`evidence_id`、`doc_id`、`title`、`source`、`version`、`effective_from`、`effective_to`、`permission`、`snippet`、`locator`。
- **权限**：只读；按 `procurement_user`/`procurement_manager`/guest 和文档权限过滤。
- **副作用**：在本地 Chroma 临时索引中检索；无业务写入。
- **依赖**：Chroma、本地确定性哈希向量、`data/fake/knowledge_documents.json`。
- **验证**：`tests/test_f2_evidence.py`；golden cases `EV-001` 至 `EV-003`；Promptfoo RAG cases。
- **边界**：当前未接入 LlamaIndex（D-002）；不返回权限外、过期或未来生效的文档。

### 6. Policy Decision Point（OPA）

- **ID**：`policy-decision-point`；版本 `0.1.0`；状态已实现并验证。
- **输入**：变更、目标采购申请、合同、预算、actor 角色、日期、重复提交标记。
- **输出**：`PolicyDecision`：`outcome`（`allow`/`deny`/`need_approval`）、`reasons`、请求金额和评估时间。
- **权限**：只读评估；默认拒绝。
- **副作用**：无；策略失败时 fail-closed。
- **依赖**：OPA 1.23.3、`policies/procurement_change.rego`、`data/fake/purchase_requests.json`。
- **验证**：`tests/test_f3_changes.py::PolicyEngineTests`、`test_policy_engine_failure_fails_closed_without_outbox`；golden cases `POL-*`。
- **边界**：不替代服务端认证；审批后的策略重评未实现（D-005）。

### 7. Governed Change Workflow（非模型工具）

- **ID**：`change-workflow`；版本 `0.1.0`；状态已实现并验证。
- **输入**：任务 ID、`BusinessPatch`、actor ID；审批时输入变更 ID、审批决策和理由。
- **输出**：`PurchaseRequestChange`（状态、策略、审批、Outbox）、`ApprovalRecord`、`OutboxEntry`。
- **权限**：提交需授权角色；审批需 `procurement_manager` 且与申请人分离；角色从服务端 `users.json` 解析。
- **副作用**：受治理地写入 SQLite 状态和 Outbox；只有授权 Outbox 才能调用 fake ERP。
- **依赖**：LangGraph interrupt/resume、SQLite checkpointer/ChangeStore、OPA、fake ERP、Audit/Trace。
- **验证**：`tests/test_f3_changes.py`；golden cases `WF-*`、`OUT-*`；F3 验收记录。
- **边界**：不通过 MCP 暴露；`--actor` 不是生产认证；Outbox worker 是一次性入口，不是常驻守护进程（D-003/D-004）。

### 8. MCP Tool Gateway（只读）

- **ID**：`mcp-procurement-tools`；版本 `0.1.0`；状态已实现并验证。
- **输入**：MCP `tools/list`；`tools/call` 的 `inventory`/`contract`/`budget` 及 `material_id`。
- **输出**：与本地工具一致的 JSON 快照；错误映射为 Tool 错误。
- **权限**：只读；Higress MCP 路由只暴露白名单工具。
- **副作用**：无业务写入。
- **依赖**：FastAPI 3.0.3 OpenAPI、Higress `mcp-server` 2.0.3、Redis、SSE `/agentos-tools/sse`、MCP Python SDK。
- **验证**：`tests/test_f4_tools_mcp.py`、`tests/test_live_mcp.py`、`scripts/verify_f4.py`；F4 验收记录。
- **边界**：不提供写回/审批工具；MCP 路由当前为本地无登录示例。

### 9. Model Gateway

- **ID**：`model-gateway`；版本 `0.1.0`；状态已实现并验证。
- **输入**：逻辑别名 `procurement-analysis`、`ModelRequest`、可选 trace/task 关联。
- **输出**：`ModelResponse`（内容、实际模型、usage、可选 reasoning）。
- **权限**：只使用逻辑别名；实际 provider、fallback 和 API Key 只在 Higress。
- **副作用**：无业务写入；向 Higress 发送请求，可选上报 OTel/Langfuse。
- **依赖**：Higress AI 路由、DeepSeek 主模型、Kimi fallback、ModelProfile、可选 Langfuse。
- **验证**：`test_higress_gateway_uses_logical_model_alias`、ModelProfile 测试、F4 failover 脚本、F5 Langfuse trace。
- **边界**：当前主备模型为 `deepseek-flash`/`kimi-k3.1-pro`；成本由 Langfuse 模型定价推断（含缓存 usage 和 `pricing_period`），provider key 不入库。

## 9. 演进摘要

| 切片 | 结果 | 详细证据 |
|---|---|---|
| F1 | Pydantic 契约、LangGraph 只读分析、FakeModel/Higress、SQLite Task/Audit、OTel | [验收记录](acceptance.md) |
| F2 | EvidenceRef、Chroma 检索、角色/版本/有效期过滤、无证据拒答 | [验收记录](acceptance.md) |
| F3 | OPA、服务端角色、审批中断/恢复、Outbox、fake ERP、幂等与人工队列 | [验收记录](acceptance.md) |
| F4 | FastAPI 工具服务、Higress REST-to-MCP、ModelProfile、主备 fallback | [验收记录](acceptance.md) |
| F5 | OTel/Langfuse、预算、28 条 golden set、Promptfoo eval/redteam | [验收记录](acceptance.md)、[验证记录](verification.md) |
| F6 | 能力卡、运行手册、演示脚本、复盘和延期项收口 | [验收记录](acceptance.md)、[历史与延期](history.md) |

## 10. 未决问题

- 生产化前接入真实认证/SSO，替换 F3 的 `--actor` 身份入口。
- 完善 Outbox 常驻 worker、调度和 `manual_review` 人工重放/自动补偿；审批后如需重评合同/预算，需在写回前增加策略重评。
- 安装 LlamaIndex 后，将 `EvidenceProvider` 的 Chroma + 本地哈希向量基线替换或补充为 LlamaIndex 检索。
- `deploy/higress/` 已有无密钥配置快照；provider token、Higress console 状态和运行环境的密钥注入仍需在部署时安全提供。
- 当前应用 trace 与 provider 返回的 `x-ds-trace-id`/`eo-log-uuid` 尚未回写到同一 span 元数据；请求头/Higress access log 关联已可用。
- Langfuse 模型定价和缓存 usage 已接入；DeepSeek 价期规则表当前覆盖 2026 年，Kimi 缓存计价未细分；Promptfoo 的 `indirect-prompt-injection` 插件与真实 SSO 仍待后续完善。