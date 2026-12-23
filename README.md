# AgentOS 最小可靠实现

围绕采购异常 **MOTOR-42** 场景，按照《企业级 AgentOS 架构设计与工程实践》的思路，构建一个最小但可靠、可验证的 AgentOS 学习项目。

- 当前状态：**B0、F1、F2、F3、F4、F5、F6 核心已完成；Run Lab 已支持自然语言输入抽取、结构化分析和可选的 AI 自然语言摘要**
- 运行形态：本地 FastAPI 工具服务 + 本地 Higress all-in-one + Redis + OPA + Langfuse OTel 观测；外部 ERP/合同/库存/预算系统使用 fake 适配器
- 项目定位：学习型 Demo，不是生产系统

## 当前切片进度

- [x] B0 最小设计基线
- [x] F1 只读采购异常分析（离线链路 + 真实 Higress smoke）
- [x] F2 证据检索（Chroma、权限/版本/有效期过滤、引用校验）
- [x] F3 受控变更单写入（OPA、服务端角色、审批、Outbox、幂等、fake ERP）
- [x] F4 Higress MCP / fallback（FastAPI/OpenAPI、REST-to-MCP、ModelProfile）
- [x] F5 系统级评测（OTel/Langfuse、预算、golden set、Promptfoo 评测与红队）
- [x] F6 平台化收口（能力卡、运行手册、演示脚本、复盘；选做第二场景未实施）
- [x] 扩展：Run Lab 本地只读分析 UI（输入、时间线、Pydantic/模型数据）

## F1 已实现

- Pydantic 契约：采购异常、库存/合同/预算快照、模型输出草稿、系统生成的 `PurchaseSuggestion`、任务和错误对象。
- 模型接入：`FakeModel` 用于确定性测试；`HigressModelGateway` 通过 OpenAI 兼容接口访问 Higress，应用只使用逻辑别名 `procurement-analysis`。
- 只读工具：从 `data/fake/` 读取库存、合同、预算；无写入工具。
- 编排：LangGraph 只读状态图，覆盖正常、非法输入、工具缺失、非法模型输出、模型调用失败等路径。
- 持久化与审计：SQLite 保存任务状态和追加式 Audit；OpenTelemetry 产生 trace_id 与 span。
- CLI：`run` 和 `show`；支持按任务 ID 重新读取已持久化任务。
- 测试：F1 阶段离线测试通过；真实 Higress smoke 测试通过（输出 `OK`）。

## F2 已实现

- `EvidenceRef`：来源、版本、有效期、权限、片段和可解析 locator。
- 7 篇 fake 制度文档，包含多版本、过期版本和经理专属文档。
- Chroma 检索 + 本地确定性哈希向量；按调用者角色、有效期、当前版本和相似度阈值过滤。
- 模型只能引用实际检索到的 `evidence_id`；未知或空引用会被拒绝。
- 无有效证据时返回 `EVIDENCE_NOT_FOUND`，不调用模型。
- F2 阶段离线测试通过；真实 Higress 带证据 smoke 已通过。

## F3 已实现

- `BusinessPatch`、`PurchaseRequestChange`、`ApprovalRecord`、`PolicyDecision`、`OutboxEntry` 等契约；变更单版本递增，目标采购申请版本通过 `expected_version` 做乐观并发检查。
- OPA/Rego 策略：金额阈值、预算、合同、版本、重复提交、角色和采购申请状态；默认拒绝并记录理由。
- 服务端角色表：`data/fake/users.json`；角色从服务端解析，不从模型或客户端传入。
- LangGraph 审批：`interrupt`/`Command.resume`；通过、拒绝、超时三条路径；SQLite checkpointer 支持重启后继续。
- Outbox：持久化写回意图、claim/lease、确定性幂等键、指数退避重试、目标版本冲突检测和人工处理队列。
- Fake ERP：SQLite 本地状态、目标版本检查、幂等写结果、可注入超时/部分成功/重试失败。
- 失败安全：无权限、策略拒绝、审批拒绝或异常 Outbox 不会产生 ERP 副作用；无法确认的超时/部分成功进入 `manual_review`。
- F3 阶段离线测试通过；真实写回治理验证见 [F3 验收记录](docs/f3-acceptance.md)。

## F4 已实现

- FastAPI 只读工具服务：`/tools/inventory`、`/tools/contract`、`/tools/budget`；OpenAPI 3.0.3。
- Higress REST-to-MCP：MCP SSE 地址 `/agentos-tools/sse`，使用 `mcp-server` 2.0.3 和 Redis 会话。
- `McpProcurementToolGateway`：实现现有 `ProcurementToolGateway` 协议，可用 `TOOL_BACKEND=mcp` 或 CLI `--tool-backend mcp` 切换。
- MCP 只暴露只读工具；F3 的写回、审批和 Outbox 仍走应用侧治理路径，不通过 MCP 暴露。
- `ModelProfile`：主模型 `deepseek-flash`、备用模型 `kimi-k3.1-pro`；运行时校验结构化输出、上下文窗口和 fallback 约束；网关只接受声明过的实际模型。
- 真实 fallback 已验证：主模型失败时切换到 `kimi-k3.1-pro`，恢复后回到 `deepseek-flash`。
- 请求关联：应用发送 `x-agentos-trace-id`/`x-agentos-task-id`，Higress access log 记录对应字段；token usage、耗时和 provider trace ID 可观察。
- `deploy/higress/` 保存无密钥配置快照；provider token 不入库。
- F4 阶段全套测试 89 个：87 个离线/集成测试通过，2 个 live 测试在离线入口跳过；live MCP、真实 Higress smoke 和 failover 测试已单独通过。
- F4 新增 Python 依赖 `fastapi`、`uvicorn`、`mcp`；如果使用 PyCharm 的 `.venv`，先执行 `python -m pip install -e ".[dev]"`（或安装同等依赖）再运行验证。

## F5 已实现

- Langfuse AI Skill 已安装到 `.dsh/skills/langfuse`；应用通过 OTel → Langfuse OTLP v4 导出 trace，Langfuse 不保存业务 Audit。
- 真实 trace 自审完成：11 个 observations、模型 generation、工具/检索/网关层级、Token、成本、时延和 `reasoning_content` 均可查询；链接见 [F5 验收记录](docs/f5-acceptance.md)。
- 增加 trace-level baggage 传播、环境字段、内容捕获开关、Langfuse 模型定价成本（含缓存命中/未命中与 `pricing_period`）、窗口/步数/Token/输出/重试预算。
- 建立 28 条版本化 golden set；pytest 按同一文件执行，Promptfoo 通过 Python test generator 派生，Langfuse 不维护第二份评测集。
- Promptfoo 0.128.0 + Node 26.15.1：模型/RAG 评测 7/7，红队 smoke 3/3（首次 grader 解析波动后重跑通过）。
- 当前全套测试 133 个：131 个通过，2 个 live 测试在离线入口跳过，35 个 subtests 通过；其中 Run Lab UI 6 个、输入抽取/输出渲染 6 个。
- F5 新增 Python 依赖 `opentelemetry-exporter-otlp-proto-http`；使用 `.venv` 时需重新执行 `python -m pip install -e ".[dev]"`。

## F6 已实现（核心）

- [能力卡](docs/capability-cards.md)：主 Agent、inventory/contract/budget、证据检索、OPA、变更工作流、MCP Gateway 和 Model Gateway 的输入输出、版本、权限、负责人、状态和依赖。
- [运行手册](docs/runbook.md)：Higress/Redis/FastAPI/OPA/Promptfoo/Langfuse 的启动、路由/MCP 配置和故障排查。
- [故障注入记录](docs/fault-injection.md) 与现有 [失败与修复记录](docs/failures.md)。
- [10 分钟演示脚本](docs/demo-script.md) 和 [项目复盘](docs/retrospective.md)。
- README、ADR 索引、延期项已复查；F6 核心不改变业务代码。
- 选做“设备维修工单”第二场景未实施；复用依据是端口/适配器、能力卡和运行手册。

## Run Lab UI（扩展）

本地只读分析过程页面：

```powershell
$env:PYTHONPATH = "src"
python -m agentos serve-ui --host 127.0.0.1 --port 9100
```

打开 `http://127.0.0.1:9100/`。

- 默认示例取自 `evals/golden_set.v1.json`
- 支持自然语言输入：由 Higress 抽取为 `ProcurementExceptionDraft`，填入结构化表单，缺失字段提示用户确认后再分析
- 支持结构化输入 + `FakeModel` 的确定性离线模式
- 分析完成后，可选由 Higress 将 `PurchaseSuggestion` 渲染为自然语言摘要
- 展示 8 个步骤：接收输入、校验输入、读取工具、检索证据、构建模型请求、调用模型、校验建议、保存并结束
- 可展开查看 `ProcurementException`、工具快照、证据、`ModelRequest`、`ModelResponse`、`PurchaseSuggestion`、AuditEvent
- 支持 `FakeModel`、`Higress` 和跟随 `.env`
- 页面只读，不包含变更/审批/Outbox 操作
- 当前运行的完整事件保留在内存中；刷新后使用 TaskRecord + AuditEvent 重建基础时间线

说明见 [Run Lab UI](docs/ui-run-lab.md)。

## 快速验证

在项目根目录执行：

```powershell
python scripts/verify_f5.py
```

该脚本设置 `PYTHONPATH=src`，运行 F1–F5 离线/集成测试和 28 条 golden set，并输出 Promptfoo/Langfuse 的 live 验证入口。F4 的 MCP live 验证仍可使用 `python scripts/verify_f4.py`（需要 Redis 和 Higress MCP 路由）。F1/F2/F3 历史入口仍可使用 `scripts/verify_f1.py`、`scripts/verify_f2.py`、`scripts/verify_f3.py`。安装 pytest 后，也可以直接执行：

```powershell
$env:PYTHONPATH = "src"
python -m pytest -q
```

手动运行只读分析：

```powershell
$env:PYTHONPATH = "src"
python -m agentos run --input data/fake/procurement_exception.json --backend fake --db-path var/f3-smoke.sqlite3
python -m agentos show --task-id <task_id> --db-path var/f3-smoke.sqlite3
```

手动运行一次受控变更（把 `<task_id>` 换成上一步返回的 ID）：

```powershell
python -m agentos submit-change --task-id <task_id> --purchase-request-id PR-MOTOR42-001 --new-quantity 100 --expected-version 1 --reason "核对合同价后调整采购数量" --actor u-zhang --db-path var/f3-smoke.sqlite3
python -m agentos approve-change --change-id <change_id> --actor u-li --reason "合同和预算已核对" --db-path var/f3-smoke.sqlite3
python -m agentos process-outbox --db-path var/f3-smoke.sqlite3
python -m agentos show-change --change-id <change_id> --db-path var/f3-smoke.sqlite3
```

`submit-change` 默认使用的 fake ERP 状态文件是 `var/fake_erp.sqlite3`；需要从初始版本重放演示时，可删除该文件或设置 `FAKE_ERP_DB_PATH` 指向新路径。

### F4 MCP 手动运行

本地 Redis 和 Higress 的网络准备（当前环境已配置）：

```powershell
docker network create agentos-f4
docker network connect agentos-f4 higress-ai-gateway
docker run -d --name higress-redis --restart unless-stopped --network agentos-f4 -p 6379:6379 redis:7-alpine
```

启动 FastAPI 只读工具服务：

```powershell
$env:PYTHONPATH = "src"
python -m agentos serve-tools --host 0.0.0.0 --port 9000 --public-base-url http://host.docker.internal:9000
```

切换分析工具后端到 MCP：

```powershell
python -m agentos run --input data/fake/procurement_exception.json --backend fake --tool-backend mcp --db-path var/f4-mcp-smoke.sqlite3
```

Higress 侧配置快照、插件和模型映射在 [deploy/higress/](deploy/higress/README.md)；provider token 仍只在 Higress 内配置。

### F5 Promptfoo 与 Langfuse

Promptfoo 评测（需要 Node 兼容 Promptfoo 0.128 和可用的 Higress AI 路由）：

```powershell
cd evals
.\node_modules\.bin\promptfoo.cmd eval -c promptfoo.config.yaml --no-cache --no-share -o ..\var\promptfoo-results.json
$env:CI = "1"
.\node_modules\.bin\promptfoo.cmd redteam run -c redteam.config.yaml --no-cache --force -o redteam.generated.yaml
cd ..
```

Langfuse 配置、真实 trace 自审和限制见 [F5 Langfuse 接入与自审](docs/f5-langfuse.md)。

### 真实 Higress smoke

先按 [.env.example](.env.example) 创建 `.env`，至少设置：

```dotenv
MODEL_BACKEND=higress
HIGRESS_BASE_URL=http://localhost:8090/v1
HIGRESS_API_KEY=<访问 Higress 的网关凭证；未启用消费者认证时可填本地占位值>
MODEL_ALIAS=procurement-analysis
```

> 本机 Higress 容器映射为宿主 `8090 -> 容器 8080`。如果 `docker ps` 显示的映射不同，以实际宿主端口为准。

并在 Higress 中配置：

- DeepSeek provider 的真实 provider API Key（只存在 Higress，不放进 `.env`）；
- AI 路由的模型匹配规则能匹配 `procurement-analysis`（推荐精确匹配，或前缀匹配 `procurement-`，不要使用前缀 `*`）；
- 逻辑别名 `procurement-analysis` 到主模型 `deepseek-flash` 的映射；
- fallback 备用模型 `kimi-k3.1-pro`，以及对应的 model-mapper 和 provider 健康检查模型；
- `data/fake/model_profiles.json` 与 Higress 中实际模型 ID 保持一致；Kimi 必须使用 API 模型 ID `kimi-k3.1-pro`，不能使用显示名。

然后执行：

```powershell
python scripts/live_higress_smoke.py
```

2026-12-20 已通过：真实请求经 Higress 到达上游模型，返回带可解析证据引用的结构化建议，测试输出 `OK`。未配置时脚本仍会明确跳过，不会伪装成功。

## 已知偏差与待补项

- `pytest 9.2.0` 已安装到当前 Python 用户环境；测试仍兼容 `unittest`，可直接运行 `python -m pytest -q`。
- `langgraph-checkpoint-sqlite 3.2.0` 已安装；F3 审批使用 SQLite checkpointer，F1/F2 仍使用 `InMemorySaver` + SQLite `TaskStore`。
- `OPA 1.23.3` 已通过 winget 安装（`open-policy-agent.opa`）；如果当前终端找不到 `opa`，请新开一个终端后再执行 `opa version`。
- `deploy/higress/` 已包含 F4 的无密钥配置快照；provider token 和 Higress 控制台状态仍需在本地安全配置，不能入库。
- 当前环境未安装 LlamaIndex，F2 证据检索使用 Chroma + 本地哈希向量作为离线基线；`EvidenceProvider` 端口保留，后续可替换为 LlamaIndex。
- F4 的 MCP 只暴露只读工具；写回、审批和 Outbox 仍由 F3 应用侧治理路径执行。若以后要通过 MCP 写回，需要重新验证权限、审批、幂等和 Outbox。
- MCP 运行依赖本地 `higress-redis` 和 FastAPI 工具服务；`verify_f4.py` 可自动启动工具服务，Redis 需要提前运行。
- 当前 FastAPI/MCP 只读入口没有登录认证，仅用于本地 Demo；生产化前需要补充调用方认证和只读工具授权。
- Higress `ai-proxy` 的失败日志可能包含已解析的 provider token；排障日志不要直接提交或分享。
- F3 的 `--actor` 是本地 Demo 的身份入口，角色始终由服务端 `users.json` 解析；真实系统仍需接入认证/SSO，不能把 actor 参数当成生产鉴权。
- F3 的 Outbox worker 目前是显式的一次性 `process-outbox` 命令/服务入口，不是常驻守护进程；超时、部分成功和冲突进入 `manual_review`，未实现自动补偿。
- Promptfoo 0.128.0 需要 Node `^22.22.2 || ^24.15.0 || >=26`；本机已升级到 Node 26.15.1。
- F5 的 Promptfoo 红队由 LLM 生成并由 LLM grader 评分，存在随机性；第一次 hijacking 评测出现 grader 解析失败，重跑 3/3 通过，失败样本已记录。
- `indirect-prompt-injection` 插件需要额外的 `indirectInjectionVar` 配置，当前未纳入 smoke；已在 F5 验收记录中列为限制。
- DeepSeek Flash 成本由 Langfuse 组织级模型定义推断，已配置高峰/Offpeak tier 和缓存 usage；`data/fake/pricing_periods.json` 当前覆盖 2026 年节假日，跨年需要更新。Langfuse API key 仍缺少 `models:CUD`，模型定义通过 UI 维护。
- F5 默认 `OTEL_CAPTURE_CONTENT=true` 只适合 fake 数据；真实部署应关闭内容捕获或实现脱敏。
- 当前没有全局 wall-clock task deadline；超时预算在模型、MCP、OPA、审批和 Outbox 边界执行。
- F6 的选做设备维修工单场景未实施；真实 SSO、MCP 写工具、常驻 Outbox worker、自动补偿和 LlamaIndex 仍明确保留在 [deferred.md](docs/deferred.md)。
- Run Lab UI 是本地只读演示页面；角色选择仅用于本地模拟，完整运行事件只保存于当前内存，刷新后只保留 TaskRecord + AuditEvent 基础时间线。

## 关键约定

- 领域对象用 Pydantic；流程用 LangGraph 编排；写入切片必须自带策略、权限、审批、幂等和恢复。
- 模型、工具和网关边界通过端口隔离。
- 应用只使用逻辑模型别名；`deepseek-flash` 等上游模型与 provider API Key 配置在 Higress。
- 应用 SDK 只保存 Higress 地址和访问网关的凭证；provider Key 不进入应用代码或仓库。
- 不引入 LiteLLM、FastMCP、Nginx、Semantica。
- 不接真实 ERP/CRM，不执行真实写入。

## 模拟数据与模拟依赖

- 采购异常、库存、合同、预算、用户、采购申请：`data/fake/*.json`
- 采购制度文档：`data/fake/knowledge_documents.json`
- 模型能力与可选成本配置：`data/fake/model_profiles.json`
- 模型价期规则（2026 年节假日）：`data/fake/pricing_periods.json`
- 模型：离线测试使用 `FakeModel`；live smoke 使用 Higress 逻辑别名与上游模型
- 检索：Chroma + 本地确定性哈希向量
- ERP：`FakeErpGateway` + SQLite，不连接真实 ERP
- 策略：本地 OPA + `policies/procurement_change.rego`
- 观测：无 Langfuse 凭证时使用 OTel no-op/本地导出；配置后发送到 Langfuse Cloud

## 文档

- [学习计划](AgentOS-Demo-学习计划.md)
- [业务链路说明](docs/business-flow.md)
- [业务调用链路图](docs/call-chain-diagram.md)
- [技术栈与自然语言处理流程](docs/tech-stack-and-natural-language-flow.md)
- [Run Lab UI](docs/ui-run-lab.md)
- [类与接口参考](docs/class-and-interface-reference.md)
- [架构说明](docs/architecture.md)
- [可靠性不变量](docs/invariants.md)
- [测试策略](docs/test-strategy.md)
- [F1 验收场景](docs/f1-acceptance.md)
- [F2 验收记录](docs/f2-acceptance.md)
- [F3 验收记录](docs/f3-acceptance.md)
- [F4 验收记录](docs/f4-acceptance.md)
- [F4 Higress 配置](deploy/higress/README.md)
- [F5 验收记录](docs/f5-acceptance.md)
- [F5 Langfuse 接入与自审](docs/f5-langfuse.md)
- [F5 Promptfoo 评测入口](evals/README.md)
- [F6 验收记录](docs/f6-acceptance.md)
- [能力卡](docs/capability-cards.md)
- [运行手册](docs/runbook.md)
- [故障注入记录](docs/fault-injection.md)
- [10 分钟演示脚本](docs/demo-script.md)
- [项目复盘](docs/retrospective.md)
- [决策索引](docs/decisions.md)
- [延期项](docs/deferred.md)
- [不变量测试追踪](docs/traceability.md)
- [失败与修复记录](docs/failures.md)
- [ADR 0001：Higress 网关](docs/adr/0001-higress-gateway.md)
- [ADR 0002：模型接入](docs/adr/0002-model-access.md)
- [ADR 0003：F3 写入治理](docs/adr/0003-f3-write-governance.md)
- [ADR 0004：F4 MCP 与 fallback](docs/adr/0004-f4-mcp-fallback.md)
- [ADR 0005：F5 可观测性与评测](docs/adr/0005-f5-observability-evaluation.md)
- [ADR 0006：Langfuse 模型定价与缓存 usage](docs/adr/0006-langfuse-model-pricing.md)
