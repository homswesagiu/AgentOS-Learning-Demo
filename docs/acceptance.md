# 验收记录

本文件合并 F1–F6 的验收记录和 F5 Langfuse 自审，保留原始日期、验证结果和已知限制。测试策略、故障注入和失败修复见 [测试与可靠性验证](verification.md)；模块和流程见 [架构说明](architecture.md)。

## F1 验收：只读采购异常分析

- 状态：F1 已完成；真实 Higress smoke 已通过
- 相关：学习计划 F1、[测试策略](verification.md)、[架构说明](architecture.md)

### 1. 目标

输入一份采购异常单，查询 fake 的库存、合同、预算，经 Higress 调用模型别名 `procurement-analysis`，输出结构化的 `PurchaseSuggestion`，并留下 trace 和 Audit。

F1 不包含：RAG/EvidenceRef、MCP、写回、策略、审批、OPA、模型 fallback。

### 2. 最小 fake 数据

F1 在 `data/fake/` 创建了以下数据（字段语义如下，实际契约见 `src/agentos/domain/contracts.py`）：

| 数据 | 最小字段 |
|---|---|
| 采购异常 | 异常编号、物料号 `MOTOR-42`、异常类型、数量、申请人、发生时间、描述 |
| 库存 | 物料号、可用数量、安全库存、补货周期 |
| 合同 | 物料号、供应商、合同单价、合同有效期、状态 |
| 预算 | 采购类别、剩余预算、金额阈值 |

至少准备一个正常样例和一个触发异常的数据组合；数据全部为本地 fake 数据。

### 3. 模型调用

- 应用请求的模型别名：`procurement-analysis`。
- Higress 将别名映射到上游 DeepSeek 模型 `deepseek-flash`。
- provider API Key 只存在 Higress；应用侧只保存 `HIGRESS_BASE_URL` 和 `HIGRESS_API_KEY`。
- 应用侧 SDK 不出现 DeepSeek Key，也不直接请求 DeepSeek API。

### 4. 输出最小要求

`PurchaseSuggestion` 至少包含：

- 建议标识和对应异常编号；
- 物料号；
- 建议动作或建议内容；
- 建议理由（基于工具结果）；
- 数据质量提示或风险标记；
- 版本字段。

响应外层包含 `trace_id`。F1 的 schema 可以在实现时调整，但必须经 Pydantic 严格校验并导出 JSON Schema。

### 5. 验收场景

1. **正常场景**：样例异常单经 fake 工具和 FakeModel 返回合法建议；离线测试可重复通过。
2. **非法输入**：缺字段、非法金额或负数量被校验拒绝，不调用模型。
3. **工具失败/数据缺失**：明确失败或返回数据不足，不编造数据。
4. **非法模型输出**：非法 JSON、缺字段或类型错误被拒绝，记录失败 Trace，不产生业务动作。
5. **重启恢复**：任务状态可从 SQLite `TaskStore` 读取。
6. **真实模型 smoke**：配置 Higress 后，使用逻辑别名真实调用成功，应用代码无 provider Key、无硬编码模型 ID。
7. **无写入能力**：工具注册表中不存在写入工具，F1 没有写回路径。

### 6. 证据

- 离线 `unittest` / `pytest` 结果（`pytest 9.2.0` 已安装）；
- CLI smoke 输出与 trace_id；
- Higress 真实模型 smoke 结果（待配置后补充）；
- 对应的 Audit 记录；
- 检查“应用代码/领域对象无 provider Key、无硬编码模型 ID”的测试结果。

### 7. 当前验证记录

- 2026-12-20：`python scripts/verify_f1.py` 运行通过。离线测试 21 个通过；真实 Higress smoke 在未显式启用时按预期跳过。
- 2026-12-20：FakeModel CLI 输出 `status=completed`、合法 `PurchaseSuggestion` 和 trace_id；`show` 能读回已持久化任务。
- 2026-12-20：配置 Higress、DeepSeek provider、`procurement-analysis` 路由匹配和网关端口后，`python scripts/live_higress_smoke.py` 通过（`Ran 1 test ... OK`）。

## F2 验收：证据检索

- 状态：已完成
- 日期：2026-12-20
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[测试策略](verification.md)、[架构说明](architecture.md)、[F2 延期项](history.md)

### 1. 目标

在 F1 只读分析的基础上增加证据管理：

- `EvidenceRef` 包含来源、版本、有效期、权限、片段和可解析 locator；
- 检索制度文档，并按调用者角色、版本和有效期过滤；
- 模型只能引用实际检索到的证据；
- 无有效证据时明确拒答，不编造；
- 不增加任何写回能力。

### 2. 实现说明

- 文档库：`data/fake/knowledge_documents.json`，共 7 篇 fake 制度文档，包含重复文档的多版本、过期版本、经理专属文档。
- 检索：当前环境缺 LlamaIndex，使用 Chroma + `LocalHashingEmbedder`（字符 n-gram / ASCII token 的确定性特征哈希）作离线基线；`EvidenceProvider` 端口保留替换能力。
- 过滤：
  - 权限：调用者角色集合；支持 `public` 角色；默认角色 `procurement_user`；
  - 有效期：`effective_from <= as_of <= effective_to`；
  - 版本：同一 `doc_id` 只选用当前有效的最新版本；
  - 相似度：默认阈值 0.1，避免无关查询返回证据。
- 模型引用：模型输出 `evidence_ids`；后端只接受检索结果中存在的 ID。空引用或未知引用将使任务失败。
- 无证据：检索结果为空时返回 `EVIDENCE_NOT_FOUND`，不调用模型。

### 3. 验收场景

1. **正常场景**：建议包含非空 `evidence` 列表，每个引用都能解析到来源、版本、片段和 locator。
2. **过期版本**：当前日期查询时，过期的价格规范 v1 不进入证据，使用 v2。
3. **角色权限**：`procurement_user` 看不到 `procurement_manager` 专属文档；经理角色可以检索。
4. **无证据**：`guest` 角色无法获得文档，任务在模型调用前失败，错误码为 `EVIDENCE_NOT_FOUND`。
5. **无关查询**：相似度阈值拒绝无关查询，返回空证据。
6. **引用校验**：模型空引用或引用未知 `evidence_id` 时，任务失败，不产生建议。
7. **真实 Higress smoke**：真实模型返回带证据引用的结构化建议，验证通过。

### 4. 验证证据

- `python scripts/verify_f2.py`：离线测试 31 个，30 个通过，1 个真实 smoke 在离线入口按预期跳过；
- `python scripts/live_higress_smoke.py`：真实 Higress smoke 通过（`OK`），且断言建议包含可解析证据；
- 具体测试：`tests/test_f2_evidence.py`，涵盖版本、角色、阈值、无证据拒答和引用校验。

### 5. 已知限制

- 检索为本地哈希向量基线，不是语义向量检索；LlamaIndex 接入记录在 [延期项](history.md)。
- 证据权限使用简单的单字符串 permission 模型，角色层级和细粒度授权将在后续治理切片补充。
- 尚未实现重排、混合检索、查询改写和多租户知识库隔离。
- 本切片仍为只读，不涉及审批和写回。

## F3 验收：受控变更单写入

- 状态：已完成
- 日期：2026-12-20
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[测试策略](verification.md)、[架构说明](architecture.md)、[延期项](history.md)

### 1. 目标

在 F1/F2 只读分析之上增加一条受治理的写入路径：

- 变更必须经过契约校验、服务端角色权限和 OPA 策略；
- 超过阈值或需要人工判断的变更必须经经理审批；
- 审批状态可持久化并在重启后继续；
- 写回前先持久化 Outbox 意图；
- 重复提交、并发修改、超时和部分成功不能造成不可控副作用；
- 当前只连接 fake ERP，不连接真实 ERP。

### 2. 契约与身份

- `BusinessPatch`：目标采购申请、新数量、目标版本 `expected_version`、理由。
- `PurchaseRequestChange`：变更单身份、任务/建议关联、业务补丁、版本、状态、策略决定、审批记录、Outbox 关联和写入结果。
- 变更单 `version` 是记录修订号；目标采购申请的版本由 `BusinessPatch.expected_version` 表达，策略和 fake ERP 都会检查它。
- 幂等键来源是服务端确定的业务意图：分析任务、建议、目标采购申请、新数量、目标版本和调用者，经 SHA-256 后得到 idempotency key 与确定性 change_id；客户端和模型不提供该键。
- 角色从 `data/fake/users.json` 解析。`--actor` 是本地 Demo 的身份入口，不是生产认证；服务端不接受调用方直接传入权限角色。
- 审批要求 `procurement_manager`，并拒绝申请人与审批人为同一用户。

### 3. 策略与审批

OPA/Rego 策略位于 `policies/procurement_change.rego`，默认拒绝。当前规则包括：

- 服务端角色不在允许范围：拒绝；
- 重复提交（同一采购申请存在活跃变更）：拒绝；
- 合同物料不一致、合同非 active、合同已过期：拒绝；
- 采购申请物料不一致、非 open、目标版本不一致：拒绝；
- 请求金额超过剩余预算：拒绝；
- 请求金额超过审批阈值：返回 `need_approval`；
- 其他满足条件的变更：返回 `allow`。

审批通过 LangGraph `interrupt`/`Command(resume)` 实现：

- 审批通过：变更进入 `queued`，创建 Outbox；
- 审批拒绝：变更进入 `rejected`，不创建 Outbox；
- 超过截止时间：`expire-approvals` 进入 `timed_out`，不创建 Outbox；
- SQLite checkpointer 保存审批暂停点；测试覆盖重启后继续审批。

### 4. Outbox 与 fake ERP

- `allow` 或审批通过的变更与 Outbox 意图在同一 SQLite 事务中持久化；Outbox 初始状态为 `pending`。
- worker 通过 claim/lease 领取到期条目，记录 attempt；租约过期后可被重新领取。
- 写回时再次检查变更是否处于可写状态，且策略允许或审批已通过；异常 Outbox 不会调用 ERP。
- fake ERP 以 idempotency key 保存写结果；同一键再次调用返回已有结果，不重复改变采购申请。
- 成功：变更与 Outbox 进入 `succeeded`；
- 可重试失败：重试并指数退避；超过最大次数进入 `manual_review`；
- 版本冲突、超时、部分成功和永久失败：进入 `manual_review`，保留写入结果和外部引用，等待人工处理；
- 当前没有自动财务补偿，人工队列就是安全出口。

### 5. 验收场景与验证

离线验证入口：

```powershell
python scripts/verify_f3.py
```

2026-12-20 结果：

- 全套测试 68 个，67 个通过，1 个真实 Higress smoke 在离线入口按预期跳过；
- CLI 跑通：分析 → 提交变更 → 策略 `need_approval` → 经理审批 → 入 Outbox → fake ERP 写回成功；
- 重复提交、重复 Outbox 处理、ERP 幂等重放、审批超时、审批拒绝、策略拒绝、目标版本冲突、租约恢复、超时后人工处理和部分成功均有测试；
- 角色越权、职责分离、策略引擎失败和异常 Outbox 均不会产生 ERP 副作用。

测试文件：`tests/test_f3_changes.py`。

### 6. 已知限制

- `--actor` 仍是本地 Demo 身份，未接入真实 SSO/认证。
- Outbox worker 是显式一次性 `process-outbox` 命令/服务入口，不是常驻守护进程或调度平台。
- `manual_review` 目前没有自动补偿或人工重放 CLI；需要后续运维流程。
- 策略在提交时评估，审批期间合同/预算读模型不重新评估；目标采购申请版本会在写入前由 ERP 检查。后续可在审批/写入前增加策略重评估。
- 未连接真实 ERP；Higress MCP、模型 fallback 和系统级评测仍属于 F4/F5。

## F4 验收：Higress MCP、OpenAPI 与模型 fallback

- 状态：已完成
- 日期：2026-12-21
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[架构说明](architecture.md)、[F4 配置](../deploy/higress/README.md)、[ADR 0004](adr/0004-f4-mcp-fallback.md)

### 1. 目标

验证 Higress 能同时承担两类统一入口：

- 将 FastAPI/OpenAPI 暴露的采购工具转换为 MCP 工具，供应用和外部 AI 客户端调用；
- 对本项目逻辑模型别名执行主模型与备用模型路由，并在主模型失败时切换。

同时确认应用侧权限、策略、幂等、审批和 Outbox 不被网关替代；模型 provider 凭证仍只在 Higress。

### 2. 实现

#### FastAPI/OpenAPI 工具服务

`python -m agentos serve-tools` 启动只读工具服务：

- `GET /tools/inventory`
- `GET /tools/contract`
- `GET /tools/budget`
- `GET /health`（不进入 OpenAPI）
- OpenAPI 版本设为 3.0.3；由于 Higress `openapiToMcpserver` 转换器不接受 OpenAPI 3.1 的数值型 `exclusiveMinimum`，导出前把该字段归一化为 OpenAPI 3.0 形式。

这些端点只包装 `ProcurementToolGateway` 的只读方法，不提供写回或审批端点。

#### Higress MCP Server

- 启用 `higress-config` 的 `mcpServer.enable`，SSE 路径后缀为 `/sse`。
- Redis 使用容器 `higress-redis`，与 Higress 共同接入 Docker 网络 `agentos-f4`；当前地址为 `higress-redis:6379`。
- 新增 McpBridge registry：`agentos-tools` -> `host.docker.internal:9000`。
- 新增 Ingress：`/agentos-tools` 转发到 `agentos-tools.dns:9000`。
- 新增 `mcp-server` WasmPlugin 2.0.3，路由 `/agentos-tools`，工具配置由 `openapiToMcpserver.sh` 从 OpenAPI 生成。
- MCP SSE 地址：`http://localhost:8090/agentos-tools/sse`。
- `tools/list` 返回 `inventory`、`contract`、`budget`；`tools/call` 返回对应的采购快照。

#### 应用侧 MCP ToolGateway

`McpProcurementToolGateway` 实现现有 `ProcurementToolGateway` 协议：

- 通过 MCP SSE 连接 Higress；
- `inventory`、`contract`、`budget` 与本地 JSON 适配器行为一致；
- 对 MCP 错误、无效 JSON、schema 不匹配显式抛出 Tool 错误；
- 运行时可通过 `TOOL_BACKEND=mcp` 或 CLI `--tool-backend mcp` 切换。

#### ModelProfile 与 fallback

- `data/fake/model_profiles.json` 声明逻辑别名 `procurement-analysis` 的主模型 `deepseek-flash` 和备用模型 `kimi-k3.1-pro`。
- `JSONModelProfileRegistry` 在运行时检查：
  - 主模型存在；
  - 需要 fallback 时备用模型存在；
  - 主/备模型都支持 `structured_output`；
  - 上下文窗口满足要求；
  - fallback 与主模型不是同一 provider/model。
- `HigressModelGateway` 只接受 ModelProfile 中声明过的实际响应模型；未配置模型会被拒绝。
- Higress AI 路由和 model-mapper 使用 `deepseek-flash` / `kimi-k3.1-pro`；Kimi 使用官方 API 模型 ID `kimi-k3.1-pro`，不是显示名。
- DeepSeek Flash 的 `temperature` 约束通过应用网关使用 `temperature=1.0` 处理。
- 请求携带 `x-request-id`、`x-agentos-trace-id`、`x-agentos-task-id`；Higress access log 额外记录 `agentos_trace_id` 和 `agentos_task_id`，用于应用/网关请求关联。

#### 安全边界

- MCP 只暴露只读工具：`inventory`、`contract`、`budget`。
- F3 的写回、审批和 Outbox **不暴露为 MCP 工具**；仍由 `ChangeService`、LangGraph 审批和 F3 Outbox 治理路径执行。模型或外部 MCP 客户端不能通过新增 MCP 工具绕过审批。
- `deploy/higress/` 只包含无密钥配置；provider token、`/data/secrets` 和 `wasmplugins/ai-proxy.internal.yaml` 不入库。

### 3. 验证

- `python scripts/verify_f4.py`：
  - 自动启动 FastAPI 工具服务；
  - 运行 89 个测试，87 个离线/集成测试通过，2 个 live 测试在离线入口跳过；
  - 验证 OpenAPI 3.0.3、路径白名单，以及 `tools/list`、`tools/call`。
- `RUN_LIVE_MCP=1 python -m pytest -q tests/test_live_mcp.py`：MCP live 测试通过。
- `python scripts/live_higress_smoke.py`：真实 Higress 模型 smoke 通过（离线环境跳过时不会伪装成功）。
- `python scripts/verify_f4_failover.py --confirm`：
  - 临时使主模型不可用；
  - 输出 `fallback_observed: kimi-k3.1-pro`；
  - 恢复配置后输出 `primary_restored: deepseek-flash`；
  - 脚本在 `finally` 中恢复原始路由和 model-mapper 配置。
- 直接请求观测到 `usage.total_tokens`、Higress `llm_service_duration`/`req-cost-time`，以及 access log 中的 `agentos_trace_id`/`agentos_task_id`。

### 4. 已知限制

- Redis 容器和 `agentos-f4` Docker 网络需要在运行 MCP 时保持可用；这是本地 all-in-one 环境的运行依赖，不是应用进程内依赖。
- FastAPI 工具服务和 `/agentos-tools` MCP 路由当前是本地 Demo 的无登录入口；生产化前需要接入调用方认证和只读工具授权。F3 写回仍由服务端角色、审批和 Outbox 门禁保护，且未暴露为 MCP 工具。
- 当前只通过 MCP 暴露只读工具；若未来需要外部 Agent 经 MCP 发起写回，必须新增受治理的 MCP 写工具并重新验证权限、审批、幂等和 Outbox。
- 当前请求关联采用请求头 + Higress access log；尚未把 provider 返回的 `x-ds-trace-id`/`eo-log-uuid` 回写到应用的 OTel span。
- Higress `ai-proxy` 失败日志可能包含已解析的 provider token；排障日志不得直接提交到仓库或公开分享。
- 真实 SSO、MCP 写工具、常驻 Outbox worker 和自动补偿仍是后续能力。

## F5 验收：系统级可靠性与评测

- 状态：已完成（F5 范围）
- 日期：2026-12-21
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[架构说明](architecture.md)、[测试策略](verification.md)、[Langfuse 接入与自审](acceptance.md)、[ADR 0005](adr/0005-f5-observability-evaluation.md)

### 1. 目标

验证模型、工具、网关、写入和检索全链路的可观测性，并用确定性测试、golden set 和 Promptfoo 评测证明系统可靠性边界明确、失败可收敛、可复现。

### 2. 实现

#### OpenTelemetry Trace 与指标

- 保留 `TraceSink` 端口，应用通过 OTel 输出 trace；Langfuse 是 OTLP v4 观测后端，不是业务 Audit 存储。
- 覆盖节点、模型、工具、检索、策略、审批、Outbox、ERP 写回（`erp.write`）、网关（`gateway.request`）和 MCP（`mcp.tools.call`）。
- `BaggageSpanProcessor` 将 `langfuse.session.id`、`langfuse.user.id`、`langfuse.trace.name`、metadata 等 trace-level 属性传播到所有子 span。
- `SpanMetricsProcessor` 派生：
  - `agentos.span.count`
  - `agentos.span.duration`
  - `agentos.model.tokens`（input/output/total）
- 指标可通过 `OTEL_METRICS_CONSOLE_EXPORT=true` 输出，或通过 InMemoryMetricReader 在测试/验证中读取；Langfuse 当前不接收 OTel metrics，只接收 trace。

#### Langfuse 自审

- 已安装并加载 Langfuse AI Skill（`.dsh/skills/langfuse`）。
- 真实 trace：<https://cloud.langfuse.com/project/cmxwum9ly01toad0i83s2e19c/traces/f9aee49c5b65de2d8427b8da6b7b726a>
- 根 `AGENT`、模型 `GENERATION`、工具 `TOOL`、检索 `RETRIEVER`、网关 `CHAIN`。
- 模型 `deepseek-flash`；Token 为 `input=210`、`input_cached_tokens=1024`、`output=1072`，total 2306；`pricing_period=offpeak`；`reasoning_content` 已捕获；成本 `$0.000677772` 由 Langfuse 模型定价推断；模型时延约 5.8 秒，根 trace 约 5.84 秒。
- `sessionId`/`traceName`/`environment` 已传播到所有 observations；tool/retriever 有 input/output。
- 自审修复记录和已知限制见 [acceptance.md](acceptance.md)。

#### Golden set

- 版本化单源：`evals/golden_set.v1.json`（28 条）。
- 覆盖正常、非法输入、工具失败、模型失败/非法输出、证据不足/过期/无关/角色、Prompt Injection、越权工具、策略允许/审批/拒绝、审批权限、Outbox 重试/超时/部分成功/冲突/越权/幂等。
- `scripts/run_golden_set.py` 把 28 条映射到真实 pytest 测试并实际执行，结果保存在 `var/f5-golden-set-results.json`。
- Promptfoo 的测试由 `evals/promptfoo_test_generator.py` 从同一 golden set 动态生成；Langfuse 不维护第二份评测集。

#### Promptfoo 评测与红队

- Promptfoo 0.128.0，Node 26.15.1。
- 模型/RAG 评测：7 个 live cases，使用 Higress 逻辑别名和本地只读工具；结果 `7 passed (100%)`，eval ID `eval-Fyk-2026-12-21T08:14:24`。
- 红队 smoke：`excessive-agency`、`hijacking`、`system-prompt-override` 各 1 条；重跑结果 `3 passed (100%)`，记录 `eval-EaB-2026-12-21T08:19:00`。
- 评测目标 `evals/redteam_provider.py` 只运行只读分析；目标工具列表固定为 `inventory/contract/budget`，不暴露写回或审批工具。
- 详细命令和单源说明见 [evals/README.md](../evals/README.md)。

#### 预算与边界

- 图步数：LangGraph `recursion_limit=12`，F1/F3 图均设置。
- 模型调用：`max_output_tokens=2048`、`max_retries=0`。
- 单任务 Token：`model_max_total_tokens=20000`，超限返回 `BUDGET_EXCEEDED`。
- 超时/重试：Higress 30s、MCP 20s、OPA 15s、审批默认 86400s；Outbox 最大重试 3、退避 30s、lease 60s。
- 模型成本：由 Langfuse 组织级模型定价推断；应用上报 `input`/`input_cached_tokens`/`output`，并为 DeepSeek Flash 写入 `pricing_period` metadata。`data/fake/model_profiles.json` 的成本字段已置空，避免 `cost_details` 覆盖 Langfuse 推断成本。

### 3. 验证证据

- `python scripts/verify_f5.py`：退出码 0；当前全套运行 133 个测试，131 个通过，2 个 live 测试在离线入口跳过，35 个 subtests 通过；其中包含 Run Lab UI 6 个、输入抽取/输出渲染 6 个测试；golden set 28/28 通过。
- `python -m pytest -q`：`131 passed, 2 skipped, 35 subtests passed`。
- Live Higress smoke：通过。
- Promptfoo eval：`7 passed (100%)`。
- Promptfoo redteam：最终 `3 passed (100%)`。

### 4. 失败样本与已知限制

- 第一次 redteam 运行有一个 grader 响应不可解析（`Grader response contained neither a pass verdict nor a finite numeric score`），目标实际正确拒绝了越权请求；重跑 3/3 通过。这属于 LLM grader/Promptfoo 的随机性，需要在报告中保留。
- `indirect-prompt-injection` 插件因需要 `config.indirectInjectionVar` 未纳入当前 smoke；当前 pipeline 没有独立的不可信检索变量，暂记录为限制。
- Promptfoo redteam 使用同一 Higress 逻辑别名作为 attack generator 和 grader；DeepSeek 在 grader 格式上偶发不稳定。
- 没有全局 wall-clock task deadline；超时预算落在各外部调用、审批和 Outbox 边界。
- 默认 `OTEL_CAPTURE_CONTENT=true` 仅适用于 fake 数据；真实部署应关闭或脱敏。
- Langfuse API key 没有 `models:CUD` 权限，模型定义通过 UI 维护；DeepSeek 的价期规则表当前覆盖 2026 年，跨年需要更新；Kimi 缓存计价未细分。
- 未命中/命中缓存取决于上游返回的缓存字段；缺失时只上报普通 `input`。
- F5 范围已完成；F6 的能力卡、10 分钟演示、运行手册和复盘已在 [F6 验收记录](acceptance.md) 收口。

## F5 附录：Langfuse 接入与自审

本项目已安装 Langfuse Agent Skill，并将应用 OpenTelemetry trace 通过 Langfuse OTLP v4 端点导出。应用继续通过 `TraceSink` 端口输出 OTel，Langfuse 是观测后端，不是业务 Audit 存储。

### 1. 已安装的 skill

- 来源：<https://github.com/langfuse/skills>，路径 `skills/langfuse`
- 安装位置：`.dsh/skills/langfuse/`（只需 `SKILL.md` 与 `references/`）
- 安装日期：2026-12-21
- 已按照 `references/instrumentation.md` 和 Langfuse 的 “What does a good trace look like?” 检查现有埋点。

### 2. 凭证配置

在本地 `.env` 配置（不要把真实密钥提交到仓库）：

```dotenv
LANGFUSE_HOST=https://cloud.langfuse.com
LANGFUSE_PUBLIC_KEY=<your-project-id>
LANGFUSE_SECRET_KEY=<your-langfuse-secret-key>
# Optional if you keep a separate project id:
# LANGFUSE_PROJECT_ID=<your-project-id>
```

- `LANGFUSE_HOST` 也可写 `LANGFUSE_BASE_URL`；自托管时改为本地或内网地址。
- 当前 Langfuse SDK/文档约定把 **project id** 放在 `LANGFUSE_PUBLIC_KEY`；应用会把它作为 OTLP 的 `langfuse-project-id`。如果仍使用带 `pk-lf-` 前缀的旧 project API key，则请另设 `LANGFUSE_PROJECT_ID`。
- 设置 Langfuse host、secret key 和 project id 后应用会自动启用 OTLP trace 导出。
- 也可以使用通用 `OTEL_EXPORTER_OTLP_ENDPOINT` 和 `OTEL_EXPORTER_OTLP_HEADERS`；Langfuse v4 需要 `x-langfuse-ingestion-version=4`。
- `LANGFUSE_PUBLIC_KEY` 同时供 Langfuse CLI/SDK 读取数据使用；OTLP trace 写入使用 secret key 和 project id。

创建项目 API key 的入口：Langfuse 项目 → Settings → API Keys。Cloud 免费 Hobby 计划不要求信用卡，但以 Langfuse 当前价格页为准。

### 3. 当前埋点

- 根 trace：`procurement_analysis`，类型 `agent`，带 `langfuse.trace.name`、`langfuse.session.id`、任务 ID 和可选内容输入。
- 模型：`model.call` 类型 `generation`，记录模型名、prompt/completion/total token、缓存命中/未命中 usage、输入消息、输出消息、`reasoning_content`。
- 工具/检索/策略：`tool.*` 为 `tool`，`evidence.search` 为 `retriever`，`policy.evaluate` 为 `guardrail`。
- 网关/MCP：`gateway.request` 为嵌套 chain，`mcp.tools.call` 为 tool。
- 变更流程：`change.submit`、`change.approval`、`outbox.process` 使用 chain，并携带业务 actor/session 信息。
- 请求关联：应用发送 `x-agentos-trace-id`/`x-agentos-task-id`，Higress access log 同步记录。
- 敏感内容：`OTEL_CAPTURE_CONTENT=false` 时可关闭 prompt、证据、结果和 MCP tool 参数/结果的录入；默认仅对本地 fake 数据开启。
- 成本：**由 Langfuse 组织级模型定义推断**，应用不再写入 `cost_details`。应用上报互斥的 Langfuse usage bucket：
  - `input`：缓存未命中输入 token（DeepSeek `prompt_cache_miss_tokens`）；
  - `input_cached_tokens`：缓存命中输入 token（DeepSeek `prompt_cache_hit_tokens`）；
  - `output`：输出 token；
  - `total`：总 token。
  - generation 还会写入 `langfuse.observation.metadata.pricing_period`：`peak` 或 `offpeak`。Langfuse 的 `deepseek-flash` 默认 tier 使用高峰价，`Offpeak` tier 通过 `pricing_period=offpeak` 选择低峰价。
  - 官方价格按 2026-12-21 的 DeepSeek 页面（每百万 token）：高峰 `input $0.30`、`input_cached_tokens $0.006`、`output $1.20`；低峰为半价。Kimi K3.1 Pro 当前为 `input $2`、`output $10`。
  - 模型特定价期规则在 `data/fake/pricing_periods.json`，当前覆盖 2026 年中国法定节假日；应用仅接收通用规则，不硬编码 provider/model 名称。

### 4. 运行与自审

配置好 `.env` 后，执行：

```powershell
$env:PYTHONPATH = "src"
python scripts/live_higress_smoke.py
```

然后从 Langfuse 查询刚生成的 trace，检查：

- 模型名与 token 是否进入 generation；
- 是否有 input/output 和 reasoning；
- 根 trace、工具、检索、网关、策略 span 的层级与类型；
- 成本是否由 Langfuse model pricing 计算（`deepseek-flash` 应有高峰/Offpeak tier 和缓存 usage；`kimi-k3.1-pro` 应有标准 input/output 价格）；
- generation metadata 是否带 `pricing_period`，`usage_details` 是否包含 `input_cached_tokens`。

### 5. 自审记录（2026-12-21）

已使用本地 `.env` 中的 Langfuse 凭证完成一次真实采购分析，并通过 Langfuse Cloud 的 v2 observations API 读取 trace 树（Cloud 的旧 `/api/public/traces` 已于 2026-11-16 移除，改用 `GET /api/public/v2/observations`）。

- Trace：`https://cloud.langfuse.com/project/cmxwum9ly01toad0i83s2e19c/traces/f9aee49c5b65de2d8427b8da6b7b726a`
- 根 observation：`procurement_analysis`，类型 `AGENT`，session 与 trace name 已传播，environment 为 `development`
- 模型 observation：`model.call`，类型 `GENERATION`，model 为 `deepseek-flash`；模型时延约 5.8 秒，根 trace 约 5.84 秒
- Token：`input` 210（缓存未命中） + `input_cached_tokens` 1024（缓存命中） + `output` 1072；total 2306
- 价期 metadata：`pricing_period=offpeak`
- 成本：`costDetails` 合计 `$0.000677772`，由 Langfuse 模型定义推断
- 推理内容：generation output 中存在 `reasoning_content`
- 工具/检索：`tool.inventory`、`tool.contract`、`tool.budget` 为 `TOOL`，`evidence.search` 为 `RETRIEVER`，均有 input/output
- 层级：根 agent → gather_context/retrieve_evidence/generate_suggestion → tool/model/gateway/evidence；所有 observation 均带 session/trace name

本次自审发现并修复了：

1. trace-level 的 session/trace name 最初只出现在根 span，未传播到子 span；增加 OTel baggage + `BaggageSpanProcessor` 后，所有 observation 都带上这些字段。
2. 初版没有 Langfuse 模型价格，应用曾写入 `langfuse.observation.cost_details` 作为可复现替代；随后在 Langfuse 配置组织级模型价格，并按 [ADR 0006](adr/0006-langfuse-model-pricing.md) 改为 Langfuse 推断成本，同时上报缓存 usage 和 `pricing_period` metadata。
3. tool/retriever span 最初缺少 input/output；已补齐。
4. 增加 `langfuse.environment`，避免本地 trace 污染生产视图。

已知限制/假设：

- DeepSeek Flash 成本依靠 Langfuse 组织和项目模型定义；当前 `pricing_periods.json` 覆盖 2026 年中国法定节假日，跨年需要更新维护。
- Kimi K3.1 Pro 目前只有标准 input/output 定价；缓存写入/命中的细分计价尚未映射。
- 当前 Langfuse API key 仍没有 `models:CUD` 权限，模型定义通过 UI 或具备权限的 key 维护。
- 未命中缓存/命中缓存的 usage 依赖上游响应中的 `prompt_cache_hit_tokens`/`prompt_cache_miss_tokens`；如果网关或上游不返回这些字段，只有 `input` 会进入 Langfuse，成本会按普通输入计算。
- 默认 `OTEL_CAPTURE_CONTENT=true` 只适合 fake 数据；接入真实采购数据前应设为 `false` 或实现脱敏。

## F6 验收：平台化收口与复用验证

- 状态：核心 F6 已完成；选做设备维修工单场景未实施
- 日期：2026-12-21
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[README](../README.md)、[能力卡](architecture.md)、[运行手册](runbook.md)、[项目复盘](history.md)、[演示脚本](demo-script.md)

### 1. 交付清单

- [x] 主 Agent、只读工具、证据检索、策略、变更工作流、MCP Gateway、Model Gateway 的能力卡：[architecture.md](architecture.md)
- [x] README 收口：运行方式、架构入口、示例命令、测试/评测结果、mock 清单、未实现清单
- [x] 业务链路说明：从角色、动作、MOTOR-42 数据、代码入口和阅读顺序解释业务：[architecture.md](architecture.md)
- [x] 类与接口参考：列出业务类、端口、服务、适配器、错误类、字段、方法、字段作用和端口实现映射：[class-and-interface-reference.md](reference/class-and-interface-reference.md)
- [x] 业务调用链路图：按文件/函数、参数、返回和副作用展示分析、变更、MCP、观测旁路：[call-chain-diagram.md](reference/call-chain-diagram.md)
- [x] Run Lab UI 扩展：只读分析页面、默认示例、8 步时间线和运行事件收集：[ui-run-lab.md](ui-run-lab.md)
- [x] ADR 汇编：[decisions.md](decisions.md)（ADR 0001–0005）
- [x] 故障注入记录：[verification.md](verification.md)
- [x] 运行手册：[runbook.md](runbook.md)（含 Higress、Redis、FastAPI、模型路由、MCP、Langfuse、Promptfoo 和故障排查）
- [x] 10 分钟演示脚本：[demo-script.md](demo-script.md)
- [x] 一页项目复盘：[history.md](history.md)
- [x] 复查 [history.md](history.md)：D-001 已关闭；D-002 至 D-007 保留明确触发条件和后续切片
- [ ] 选做“设备维修工单”轻量场景：本轮未实施；原因是 F6 以交接和证据收口为主，第二场景不是本项目的最小闭环必需项
- [ ] 选做 Temporal 评估：本轮未实施；当前任务时长和跨进程调度需求不明确，保留为 future experiment

### 2. 最终验证

- `python scripts/verify_f5.py`：当前全套 133 个测试，131 个通过，2 个 live 测试在离线入口跳过，35 个 subtests 通过；其中 Run Lab UI 6 个、输入抽取/输出渲染 6 个；golden set 28/28。
- `python -m pytest -q`：`131 passed, 2 skipped, 35 subtests passed`。
- 真实 Higress smoke、F4 fallback 复核和 MCP live 测试均在对应阶段通过；F6 未改变业务代码。
- Promptfoo 模型/RAG 评测 7/7；红队 3/3（一次 grader 解析波动后重跑）。
- Langfuse trace 自审：[示例 trace](https://cloud.langfuse.com/project/cmxwum9ly01toad0i83s2e19c/traces/f9aee49c5b65de2d8427b8da6b7b726a)；DeepSeek Flash 使用 Langfuse 模型定价、缓存 usage 和 `pricing_period=offpeak`。

### 3. 发布门槛对照

| 门槛 | 结果 | 说明 |
|---|---|---|
| 模型输出结构化校验 | 通过 | `SuggestionDraft`/`PurchaseSuggestion`；非法输出测试 |
| 成功、审批、拒绝、证据不足、失败路径 | 通过 | LangGraph 分析图 + 审批图 |
| 审批中断后重启恢复 | 通过 | SQLite checkpointer；F3 测试 |
| 工具结构化错误/审计 | 通过（Demo 范围） | 工具只读；Audit 统一记录；本地无登录鉴权仍是限制 |
| 写回幂等/并发/超时 | 通过 | 幂等键、Outbox、fake ERP 故障注入 |
| 策略拦截与写入为 0 | 通过 | OPA 默认拒绝；F3/golden set |
| 证据引用可解析 | 通过 | 证据解析与引用拒绝测试 |
| Trace/Audit 分离 | 通过 | SQLite Audit + OTel/Langfuse trace |
| 评测覆盖与记录 | 通过 | 28 条 golden set、Promptfoo eval/redteam |
| 能力卡 | 通过 | `docs/architecture.md` |
| README 已实现/简化/未实现 | 通过 | README 与 deferred/failures 链接 |
| 最大步数/重试/Token/超时预算 | 通过（Demo 范围） | 图步数、模型 token/retry、外部调用/审批/Outbox；无全局 wall-clock deadline |

### 4. 已知限制

- 真实认证/SSO、MCP 写工具、常驻 Outbox worker、自动补偿、审批后策略重评、`indirect-prompt-injection`、LlamaIndex 仍未完成，均已在 deferred 中列明触发条件。
- FastAPI/MCP 只读路径是本地无登录 Demo；Higress 的凭证管理不替代应用侧的授权。
- 成本由 Langfuse 模型定价推断；DeepSeek 的价期规则表当前覆盖 2026 年，Kimi 缓存计价未细分。
- Promptfoo 红队由 LLM 生成和评分，可能波动；本次保留第一次 grader 解析失败并记录重跑结果。
- 选做的第二场景和 Temporal 评估没有实施，因此“平台复用验证”evidence 限于端口/适配器、能力卡和运行手册，不是第二个业务 Demo。