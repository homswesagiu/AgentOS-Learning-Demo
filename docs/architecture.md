# 架构说明（B0）

- 状态：B0、F1、F2、F3、F4、F5、F6 核心已完成；Run Lab 与自然语言输入/输出转换已完成
- 日期：2026-12-23
- 相关文档：[学习计划](../AgentOS-Demo-学习计划.md)、[技术栈与自然语言处理流程](tech-stack-and-natural-language-flow.md)、[Run Lab UI](ui-run-lab.md)、[ADR 0001](adr/0001-higress-gateway.md)、[ADR 0002](adr/0002-model-access.md)、[ADR 0003](adr/0003-f3-write-governance.md)、[ADR 0004](adr/0004-f4-mcp-fallback.md)、[ADR 0005](adr/0005-f5-observability-evaluation.md)、[ADR 0006](adr/0006-langfuse-model-pricing.md)、[可靠性不变量](invariants.md)、[F6 验收记录](f6-acceptance.md)

## 1. 范围与质量目标

Demo 围绕“采购异常 MOTOR-42”实现一条业务闭环：只读分析、证据检索、受控变更单写入。

质量目标按优先级排列：

1. **可靠性**：写入幂等、状态可恢复、失败状态明确；
2. **安全性**：服务端鉴权、策略默认拒绝、审批、不可信输入不升级为指令；
3. **可追溯**：业务 Audit 与执行 Trace 分离，证据可解析；
4. **可验证性**：每个功能切片都有可复现证据；
5. **可维护性**：模块化单体，端口隔离技术实现。

**非目标**：生产部署、多 Agent、多租户、真实 ERP/CRM 写入、Kubernetes 平台化。

## 2. 运行时流程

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

## 3. 模块与端口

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

## 4. 外部边界与关键取舍

- 模型：应用通过 OpenAI 兼容接口访问 Higress，应用侧只认逻辑别名；provider Key 只在 Higress。
- 工具：F1–F3 先用本地 JSON 适配器；F4 以 FastAPI REST/OpenAPI 暴露只读工具，再由 Higress 的 REST-to-MCP 提供 MCP 接口。写回、审批和 Outbox 不暴露为 MCP 工具。
- 网关：Higress 是唯一网关；不引入 LiteLLM、FastMCP、Nginx。
- 证据：结构化事实从工具查询；向量检索只处理非结构化文档。
- 状态：LangGraph 负责分析与审批编排；SQLite 保存业务状态、Outbox 和 F3 审批 checkpoint；跨进程长任务暂留 Temporal 选做。
- 写入：F1/F2 不提供写工具；F3 只通过 `ChangeService` + OPA + 审批 + Outbox 写 fake ERP，禁止模型直接写回。
- 身份与策略：角色由服务端 `users.json` 解析；`--actor` 仅作为本地 Demo 的身份入口，不是生产认证。
- ERP：F3 的 fake ERP 是独立 SQLite 适配器，支持目标版本检查、idempotency key、重试注入、超时和部分成功。

## 5. 失败与威胁模型

| 风险 | 典型场景 | 控制 | 验证切片 |
|---|---|---|---|
| 模型输出不可信 | 非法 JSON、缺字段、幻觉、Prompt Injection | 结构化校验、证据约束、Prompt 中把输入当数据、工具白名单 | F1、F2、F5 |
| 越权动作 | 模型或客户端伪造角色、调用未授权工具 | 服务端鉴权、策略默认拒绝、审批 | F3、F4 |
| 重复或不确定写入 | 重复提交、超时、并发、部分成功 | 幂等键、Outbox、重试、冲突检测、补偿/人工队列 | F3、F5 |
| 错误证据 | 过期版本、无权文档、证据缺失 | EvidenceRef、版本/有效期/权限过滤、无证据拒答 | F2、F5 |
| 网关/供应商故障 | 模型不可用、fallback、MCP 错误 | 显式错误、ModelProfile 能力约束、Higress fallback、故障注入 | F4、F5 |
| 状态丢失 | 进程崩溃、重启 | checkpoint、副作用前持久化、恢复测试 | F1、F3 |
| 不可追溯 | Audit 缺失、Trace 断链 | trace_id、追加式 Audit、OTel 埋点 | F1、F5 |

## 6. F1 边界

F1 是第一个可用能力：输入一份采购异常单，查询 fake 的库存、合同、预算，经 Higress 调用 `procurement-analysis` 模型别名，输出结构化、可追溯的 `PurchaseSuggestion`。

F1 不包含：RAG/EvidenceRef、MCP 工具接入、写回、策略/审批、OPA、模型 fallback。它必须包含：Pydantic 契约、LangGraph 状态、FakeModel 测试、Higress 真实模型 smoke test、任务状态持久化、trace_id 和基础 Audit。

当前 F1/F2 实现仍使用 LangGraph `InMemorySaver` 与 SQLite `TaskStore` 持久化任务状态；F3 审批使用已安装的 `langgraph-checkpoint-sqlite` 保存暂停点。离线测试兼容 `pytest` 和 `unittest`，`pytest 9.2.0` 已安装。真实 Higress smoke 已于 2026-12-20 通过。

## 7. F2 证据检索

F2 在只读路径中增加 `EvidenceRef` 和 `EvidenceProvider`：

- 7 篇 fake 制度文档，含多版本、过期版本和角色专属文档；
- 使用 Chroma + `LocalHashingEmbedder` 做当前可离线运行的检索基线；
- 调用者角色、有效期、当前版本和相似度阈值在检索时过滤；
- 模型只能引用检索结果中的 `evidence_id`，未知或空引用会被拒绝；
- 无有效证据时返回 `EVIDENCE_NOT_FOUND`，不调用模型；
- 结构化事实仍通过工具获取，不进入向量库。

F2 的离线测试和真实 Higress 带证据 smoke 均已通过。LlamaIndex 因当前环境不可安装尚未接入，记录在 [延期项](deferred.md)。

## 8. F3 受控变更单写入

F3 增加一条独立的受治理写路径：

- `BusinessPatch` + `PurchaseRequestChange` 记录目标采购申请、目标版本和变更单版本；幂等键由服务端业务意图派生；
- `JSONUserDirectory` 提供简单服务端角色表；提交和审批都从 actor 解析角色；
- OPA/Rego 实现金额阈值、预算/合同/版本/重复/角色等规则，默认拒绝；
- LangGraph 在需要审批时 `interrupt`，审批通过/拒绝/超时使用 `Command.resume`；审批暂停点保存在 SQLite checkpointer；
- 策略允许或审批通过后，变更单与 Outbox 在同一 SQLite 事务中入队；
- `process-outbox` 通过 claim/lease 领取任务，调用 fake ERP；成功、可重试失败、冲突、超时、部分成功分别处理；
- 写回前再次检查策略/审批状态，异常 Outbox 不能调用 ERP；fake ERP 以幂等键阻止重复副作用；
- 超时、部分成功、冲突和重试耗尽进入 `manual_review`，不做自动补偿。

F3 验收见 [F3 验收记录](f3-acceptance.md)。当前 Outbox worker 是一次性命令/服务入口，不是常驻守护进程。

## 9. F4 网关、MCP 与模型 fallback

F4 在网关边界增加两条能力，同时保持应用侧治理：

- FastAPI 暴露只读的 inventory/contract/budget 端点及 OpenAPI 3.0.3；
- Higress 通过 Redis + `mcp-server` 2.0.3 将 REST API 转为 MCP，SSE 地址为 `/agentos-tools/sse`；
- `McpProcurementToolGateway` 实现现有工具协议，`TOOL_BACKEND=local|mcp` 可切换；
- MCP 只暴露只读工具；写回、审批和 Outbox 仍走 F3 的 `ChangeService` 路径；
- OPA、权限、幂等和 Outbox 的约束没有被迁到网关，Higress 只承担模型路由、fallback 和 MCP 协议托管；
- ModelProfile 声明主/备用模型能力；运行时验证 `structured_output`、最低上下文和 fallback 约束；网关只接受声明过的实际响应模型；
- 主模型为 `deepseek-flash`，备用模型为 `kimi-k3.1-pro`；fallback 策略、模型映射和健康检查配置已校正；
- 应用发送 `x-agentos-trace-id`/`x-agentos-task-id`，Higress access log 记录对应字段；token usage 和时延可从响应/Higress `ai_log` 观察；
- `deploy/higress/` 保存无密钥配置快照；provider token 和 `/data/secrets` 不进入仓库。

F4 验收见 [F4 验收记录](f4-acceptance.md)。MCP 写工具若未来需要开放，必须重新验证权限、审批、幂等和 Outbox；当前刻意不开放。

## 10. F5 可观测性、预算与评测

F5 不改变业务写入路径，而是在其外围增加观测和发布前证据：

- 应用继续通过 `TraceSink` 输出 OTel；Langfuse 通过 OTLP v4 接收，业务 Audit 仍只在 SQLite；
- 日志/trace 覆盖节点、模型、工具、检索、策略、审批、Outbox、ERP 写回、网关和 MCP；
- `BaggageSpanProcessor` 将 session/user/trace name 等 trace-level 属性传播到全部 observations；
- `SpanMetricsProcessor` 派生 span 数量和时延、模型 input/output/total token；指标可通过 console 或 InMemoryMetricReader 查看；
- 增加图步数、单任务 token、输出 token、模型重试预算，超限显式失败；
- 模型成本由 Langfuse 组织级模型定价推断；应用上报 `input`/`input_cached_tokens`/`output` 和 `pricing_period` metadata，`ModelProfile` 的 cost 字段仅保留为可选回退；
- 28 条 golden set 是唯一版本化评测源：pytest 映射执行，Promptfoo 动态生成；Promptfoo 用于 live 模型/RAG 评测和红队；
- `OTEL_CAPTURE_CONTENT=false` 可关闭 prompt/证据/工具内容捕获。

F5 验收见 [F5 验收记录](f5-acceptance.md)，Langfuse 自审见 [f5-langfuse.md](f5-langfuse.md)。Promptfoo 红队当前有 LLM grader 随机性，且 `indirect-prompt-injection` 因缺少变量配置未纳入。

## 11. Run Lab 与自然语言输入/输出

在既有只读分析链路之外增加本地 Run Lab：

- 自然语言经 Higress 抽取为 `ProcurementExceptionDraft`，用户确认后才进入原有分析；
- 分析完成后，可选由 Higress 把已经校验的 `PurchaseSuggestion` 渲染为自然语言摘要；
- 结构化输入 + `FakeModel` 的确定性离线模式保留；
- 抽取模型、分析模型、摘要模型职责分离；模型仍不直接写 ERP、不创建变更单、不执行审批；
- 完整事件和时间线只在当前 UI 运行内存中保留，刷新后使用 TaskRecord + AuditEvent 回退；
- 技术栈和端到端流程见 [技术栈与自然语言处理流程](tech-stack-and-natural-language-flow.md)，页面与 API 见 [Run Lab UI](ui-run-lab.md)。

## 12. 未决问题

- 生产化前接入真实认证/SSO，替换 F3 的 `--actor` 身份入口。
- 完善 Outbox 常驻 worker、调度和 `manual_review` 人工重放/自动补偿；审批后如需重评合同/预算，需在写回前增加策略重评。
- 安装 LlamaIndex 后，将 `EvidenceProvider` 的 Chroma + 本地哈希向量基线替换或补充为 LlamaIndex 检索。
- `deploy/higress/` 已有无密钥配置快照；provider token、Higress console 状态和运行环境的密钥注入仍需在部署时安全提供。
- 当前应用 trace 与 provider 返回的 `x-ds-trace-id`/`eo-log-uuid` 尚未回写到同一 span 元数据；请求头/Higress access log 关联已可用。
- Langfuse 模型定价和缓存 usage 已接入；DeepSeek 价期规则表当前覆盖 2026 年，Kimi 缓存计价未细分；Promptfoo 的 `indirect-prompt-injection` 插件与真实 SSO 仍待后续完善。
