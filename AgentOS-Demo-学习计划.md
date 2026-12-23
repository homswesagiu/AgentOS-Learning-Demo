# AgentOS 最小可靠实现学习计划

- **依据**：《企业级 AgentOS 架构设计与工程实践》及《全书解读》大纲
- **参考大纲**：`C:\Users\G5z7z\Desktop\企业级AgentOS架构设计与工程实践_全书解读.pdf`（8 页摘要，非原书正文或原书代码）
- **定位**：范围最小、工程要求不降级；最终交付一个可靠、严谨、可演示的最小 AgentOS
- **计划周期**：2–3 周业余时间，预计 30–48 小时
- **主场景**：采购异常 MOTOR-42
- **覆盖范围**：单场景最小闭环 + 可靠性与平台化基础
- **关键取舍**：Higress 统一承担模型网关与 MCP 接入，替代 LiteLLM / FastMCP；应用仅使用逻辑模型别名，provider Key 只在 Higress；不引入 Nginx、Semantica
- **状态**：B0、F1、F2、F3、F4、F5、F6 核心已完成；Run Lab 只读分析 UI 与自然语言输入/输出转换已完成
- **版本**：v1.6（2026-12-23）

> **文档合并说明（2026-12-23）**：docs 目录已收敛为 `architecture.md`、`acceptance.md`、`verification.md`、`history.md` 等少数文件。本文是过程记录，正文里出现的旧文件名（如 `f1-acceptance.md`、`deferred.md`、`test-strategy.md`）指合并前的交付文档；当前入口以 README 的文档索引为准。

> **v0.2 调整**：实施顺序不再按书中章节推进，而是按依赖关系、风险、可验证性和返工成本排序。章节只作为知识索引，不作为进度条。
>
> **v0.3 调整**：按功能去重原则，以 Higress 替代 LiteLLM 的模型路由/降级职责，以及 FastMCP 的 MCP 协议暴露职责；工具改为 REST/OpenAPI + Higress REST-to-MCP。Langfuse、Promptfoo 纳入对应阶段，Nginx、Semantica 不进入主线。
>
> **v0.4 调整**：增设“过程确认”表，为每个阶段补充意义与可校验证据；每个阶段必须提供可重复执行的验证入口，没有证据不得推进。
>
> **v0.5 调整**：以功能切片替代 P0–P5 大阶段；P0 压缩为最小设计基线 B0。核心切片为 F1 只读分析、F2 证据、F3 受控写入、F4 Higress MCP/fallback、F5 系统评测、F6 平台化；质量要求内建在每个切片，只有能力深度可以延后。
>
> **v0.6 调整**：固化模型接入约定。应用只使用逻辑模型别名，provider API Key 和模型路由只在 Higress；应用 SDK 仅配置网关地址和访问网关凭证；用 ModelProfile 声明能力要求，fallback 只能路由到满足要求的模型。
>
> **v0.7 调整**：F1 离线实现完成：Pydantic 契约、LangGraph 只读状态图、FakeModel/Higress 适配器、只读工具、SQLite TaskStore/Audit、OpenTelemetry trace、CLI 和离线测试。由于当前环境无法联网安装依赖，测试使用 `unittest`，图内 checkpoint 暂用 `InMemorySaver`，任务状态由 SQLite `TaskStore` 持久化；真实 Higress smoke 仍待配置。
>
> **v0.8 调整**：F1 真实 Higress smoke 已通过（经 Higress 逻辑别名调用上游模型，返回结构化建议）。F1 完成；下一步进入 F2 证据检索。
>
> **v0.9 调整**：F2 完成：EvidenceRef、制度文档库、Chroma 检索、版本/有效期/角色权限过滤、模型引用校验、无证据拒答和真实 Higress 带证据 smoke 均通过。当前环境缺 LlamaIndex，检索先用 Chroma + 本地确定性哈希向量；EvidenceProvider 端口保留后续替换能力。
>
> **v1.0 调整**：F3 完成：OPA/Rego 策略、服务端角色、LangGraph 审批中断/恢复、SQLite checkpointer、Outbox、幂等键、重试/冲突/部分成功处理、fake ERP 写回、Audit/Trace 和故障测试均通过。写回仍只连接 fake ERP，未连接真实 ERP。
>
> **v1.1 调整**：F4 完成：FastAPI/OpenAPI 工具服务、Higress MCP Server（REST-to-MCP）、应用侧 MCP ToolGateway、ModelProfile 运行时校验、主模型与备用模型配置、真实失败切换测试和请求关联日志均已验证。MCP 只暴露只读工具；写回、审批和 Outbox 仍走 F3 应用侧治理路径。
>
> **v1.2 调整**：F5 完成：安装 Langfuse AI Skill，接入 OTel → Langfuse OTLP v4 并完成 trace 自审；补充模型 token/成本/时延、baggage 传播、预算 enforcement、28 条版本化 golden set、Promptfoo 模型/RAG 评测与 3 个红队插件 smoke。Promptfoo redteam 的 LLM grader 有一次解析波动，目标拒绝了越权请求并重跑通过。
>
> **v1.3 调整**：F6 核心完成：能力卡、README 收口、ADR 汇编、故障注入记录、运行手册、10 分钟演示脚本和项目复盘已交付；`deferred.md` 已复查。选做“设备维修工单”第二场景未实施，核心交付不包含新业务功能。
>
> **v1.4 调整**：Langfuse 模型定价接入完成：DeepSeek Flash 使用高峰/低峰 tier、缓存命中/未命中 usage 和 `pricing_period` metadata，应用不再发送 `cost_details`；新增 2026 年价期规则和 9 个测试。
>
> **v1.5 调整**：Run Lab 只读分析 UI 完成：`serve-ui`、8 步时间线、默认示例、Pydantic/工具/证据/ModelRequest/ModelResponse/建议展示、内存运行事件和审计回退时间线；新增 5 个 UI 测试，不改变业务写入边界。
>
> **v1.6 调整**：两种分析模式补齐：自然语言经 Higress 抽取为 `ProcurementExceptionDraft`，用户确认后进入既有分析；分析完成后可由 Higress 将结构化建议渲染为自然语言；结构化输入 + FakeModel 模式保留。新增输入抽取、输出渲染和对应测试。

---

## 1. 定位与目标

完成一个**单场景、端到端、可靠、可验证**的最小 AgentOS，并能够清楚回答：

1. Agent 与 AgentOS 的边界是什么？
2. 为什么业务契约要先于 Prompt？
3. 为什么流程骨架、策略、权限和审批不能完全交给模型？
4. 工具、知识和模型如何被统一接入、替换和治理？
5. 写入类操作如何做到幂等、可恢复、可审计？
6. 如何用测试、故障注入和评测证明系统可靠，而不是“感觉能用”？

**质量目标**：可靠性、安全性、可恢复性、可观测性、可测试性、可维护性。

**非目标**：生产系统、多 Agent 协作、多租户、真实 ERP/CRM 接入、Kubernetes 部署、平台运营门户。这些先只做记录，不进入本次实现。

---

## 2. 实施方式与排序依据

### 2.1 以功能切片为推进单位

书中的章节是**知识索引**，不是施工顺序。本项目以**可独立验收的功能切片**作为开发单位：每个切片都要有输入、输出、异常路径和验收证据；章节只是回查知识点的位置。

排序仍按下面四个维度确定：

| 维度 | 判断规则 | 对顺序的影响 |
|---|---|---|
| 依赖关系 | 先稳定数据契约和端口，再接模型、工具、知识等适配器；写回依赖任务状态、策略与恢复 | 契约与核心状态先于外部能力 |
| 风险 | 错误写回、重复写回、越权、不可恢复的代价最高 | 任何写入切片必须同时完成策略、权限、审批、幂等和恢复；只读切片可以先做 |
| 可验证性 | 每个切片先用 fake 验证确定性边界，再接入真实模型/网关 | 先验证核心，再引入外部不确定性 |
| 返工成本 | 审计、Trace、幂等键、权限边界一旦缺少，后期补成本很高 | 可观测性与治理边界前移 |

### 2.2 本计划的核心原则

1. **先定约束，再选实现**：先明确可靠性不变量、失败模型和质量门槛，再决定如何用框架实现。
2. **功能切片可验收**：每个切片以系统能可靠完成的行为为单位，不以“用了某个框架”为单位。
3. **确定性边界先于模型**：模型始终通过 `ModelGateway` 接入；每个切片先用 fake/测试替身验证契约和状态，再用 Higress 联调真实模型。
4. **写入切片必须自带治理**：只要切片暴露写回能力，就必须同时完成策略、权限、审批、幂等和恢复，不能先打开写入再补。
5. **接口先于适配器**：先定义端口，再接 Higress、LlamaIndex、OPA 等实现，避免业务逻辑绑定某个框架。
6. **质量内建，不靠最后补测**：Trace、Audit、错误分类、自动化测试从第一条切片开始建立；F5 只做系统级加固和评测，不是第一次测试。
7. **先单场景做深，再验证复用**：平台抽象来自真实的重复，不来自想象中的复用。
8. **选做能力必须通过稳定接口接入**：Temporal、第二场景、能力目录不得破坏核心用例。

> 结论：**功能切片是交付单位，质量是每片的验收条件**。结构正确性在切片内完成，能力深度可以后续增强。章节编号只用于回查，不是进度条。

---

## 3. 范围与三条主线

### 3.1 交付边界

本次交付是一个**单场景、单租户、模块化单体**的最小可靠 AgentOS：

- 采购异常 MOTOR-42 一条业务闭环；
- 一个业务 Agent，不做多 Agent 协作；
- 外部 ERP、合同、库存、预算系统全部使用本地 fake 适配器；
- 不拆微服务，不引入 K8s；
- 允许后续接入 Temporal 和第二业务场景，但不作为主线前置条件。

大纲的四阶段只作为能力成熟度参考，不作为排期顺序：

| 大纲阶段 | 本计划的处理 | 说明 |
|---|---|---|
| 第一阶段：业务 Agent、结构化对象、只读工具接入 | 完整实现 | 主要在 F1–F2 完成 |
| 第二阶段：工作流、权限、审批、审计和受控写回 | 完整实现 | 在 F3 写入切片中完成 |
| 第三阶段：模型网关、RAG、长任务、评测和成本治理 | 做核心部分 | 模型在 F1、RAG 在 F2、网关在 F4、评测在 F5；Temporal 选做 |
| 第四阶段：能力目录、多 Agent、多租户和运营体系 | 仅做最小能力卡 | F6 仅做能力卡；多 Agent、多租户不做 |

### 3.2 三条主线

每个模块都应至少服务于以下一条主线：

1. **结构化**：用业务契约约束模型输出，让自然语言进入可校验、可传递的业务流程。
2. **可控**：用策略、权限、审批和审计约束 Agent 自主性，不让模型直接成为业务规则执行者。
3. **可复用**：让模型、工具、知识、治理、观测能力成为共享底座，而不是写死在某个 Agent 里。

### 3.3 三条边界

- 不接真实 ERP/CRM，不执行真实写入；所有外部系统用本地 mock 工具模拟。
- 不为了“企业级”引入微服务、K8s、复杂 IAM 或完整 OPA 策略库。
- 不先做两个场景；主场景闭环完成后再验证复用。

---

## 4. 场景：采购异常 MOTOR-42

### 4.1 运行时主流程

1. 接收一份“采购异常”输入 JSON（业务数据全部 fake）。
2. 通过只读工具查询库存、合同、预算。
3. 通过 RAG 检索采购制度或操作规范，并保留证据引用。
4. 模型生成结构化的采购建议，写入 `PurchaseSuggestion`。
5. 校验模型输出，形成 `PurchaseRequestChange` 和 `BusinessPatch`。
6. 执行权限和策略检查，决定 `allow / deny / need_approval`。
7. 高风险操作触发人工审批并中断，审批结果决定继续或终止。
8. 审批通过后，通过写回工具提交变更；要求幂等、可重试、可补偿。
9. 记录执行 Trace、业务 Audit、关键指标和评测结果。

> 这是**运行时的业务顺序**，不是实现顺序。F1 先用确定性 fake 模型和本地只读工具验证核心边界，再在同一片接入 Higress 真实模型；F2 增加 RAG，F3 才打开写入，F4 再接入 MCP 工具协议。

### 4.2 必须覆盖的异常

- 证据不足；
- 文档版本过期或无权限；
- 金额超过阈值，需要审批；
- 预算不足或合同冲突；
- 审批被拒绝；
- 重复提交或并发修改；
- ERP 超时、部分成功；
- 模型输出不合法或工具返回错误；
- 检索内容或用户输入中的 Prompt Injection；
- 未授权或不在白名单中的工具调用。

---

## 5. 架构、不变量与接口

### 5.1 七层能力的落点

| 能力层 | 本计划落点 | 技术 / 适配器 | 功能切片 | 书中依据 |
|---|---|---|---|---|
| 业务契约层 | `domain/`：按切片逐步引入输入与建议（F1）、`EvidenceRef`（F2）、变更/审批对象（F3） | Pydantic v2 | F1、F2、F3 | 第 1–2 章 |
| Agent 编排层 | `application/`：F1 只读状态图；F3 增加审批/写入分支 | LangGraph + SQLite TaskStore（官方 checkpointer 待补） | F1、F3 | 第 3 章 |
| 模型服务层 | `ModelGateway`：F1 用 FakeModel 验证测试，并用 Higress 接入真实主模型；F4 增加备用模型与 fallback | FakeModel（F1 测试）、Higress AI 网关（F1 起） | F1、F4 | 第 4 章 |
| 工具与知识层 | `ToolGateway`、`EvidenceProvider`：F1 本地只读工具，F2 RAG，F3 fake ERP 写回，F4 REST/OpenAPI + Higress MCP | 本地适配器（F1）、Chroma + 本地哈希向量（F2；LlamaIndex 待替换）、FastAPI/REST + Higress MCP（F4） | F1–F4 | 第 5–6 章 |
| 治理控制层 | F3 起：策略、权限、审批、幂等、Outbox、补偿 | OPA/Rego + SQLite | F3 | 第 7 章 |
| 运行保障层 | `TaskStore`、`AuditSink`、`TraceSink`：F1 建立基础 Trace/Audit；F5 接入 Langfuse、Promptfoo 和系统级评测 | SQLite、OpenTelemetry、Langfuse、pytest 9.2.0 / unittest（兼容）、Promptfoo | F1、F4–F5 | 第 8 章 |
| 平台运营层 | 能力卡、运行手册、复用验证 | YAML 或 README | F6 | 第 10–12 章 |

### 5.2 可靠性硬不变量

以下条件在整个生命周期内都必须成立，后续每个切片都要有对应的自动化测试：

1. **模型不能直接写入**：模型输出必须经过契约校验、策略检查、必要的审批和写回门禁。
2. **写操作必须幂等**：每次写回都有稳定幂等键；重复请求不得产生重复副作用。
3. **状态先于副作用**：写回前先持久化意图；外部结果必须记录；中断后可恢复，部分成功可补偿或转人工。
4. **策略默认拒绝**：权限和策略在服务端执行，策略结果、理由和输入都可追溯。
5. **结构化事实走工具**：库存、合同、预算等结构化数据必须通过工具查询，不进入向量库。
6. **证据可验证**：证据包含来源、版本、有效期、权限和片段；无证据时拒答或明确降级，不编造。
7. **Trace 与 Audit 分离**：业务责任行为必须进入追加式 Audit；执行链路必须可 Trace。
8. **实现可替换**：领域层不依赖特定模型厂商、工具协议或策略引擎类型。
9. **不可信输入不升级为指令**：用户输入、检索内容和工具返回都只是数据，不得绕过工具白名单和策略。
10. **失败必须显式**：每个任务有最大步数、重试次数、Token 和超时预算；超限时进入明确失败或人工处理状态。

### 5.3 技术边界与关键取舍

- **模块化单体优先**：同一进程内按职责划分模块，不拆微服务。
- **MCP 只负责工具接入**：身份、授权、审计、限流和危险操作审批必须在工具治理层补足。
- **LangGraph 与 Temporal 分工**：先用 LangGraph 表达任务内状态、节点和中断；跨进程、跨小时/天的长任务需求确认后再评估 Temporal，不提前引入。
- **Higress 是模型与 MCP 的统一入口，不是治理的全部**：模型路由、fallback、Token 观测，以及 REST-to-MCP 工具接入由 Higress 承担；模型输出校验、权限、审批和写回约束仍由系统自己的治理层负责。
- **不再引入 LiteLLM 和 FastMCP**：Higress 替代 LiteLLM 作为模型网关，替代 FastMCP 作为 MCP 协议暴露层；工具业务逻辑仍由应用代码实现，通过 REST/OpenAPI 暴露给 Higress 转换。
- **单一网关**：Higress 作为本项目唯一网关；不叠加 Nginx，Nginx 只在未来独立部署出现 TLS 或静态托管需求时再评估。
- **不引入 Semantica**：当前证据与审计问题由 `EvidenceRef` + SQLite Audit 解决；若后续出现图谱、多跳溯源需求，再做独立 spike。
- **LLM 只做语义理解与生成**：状态迁移、权限、金额阈值、合同冲突和审批条件由确定性代码/策略引擎控制。

### 5.4 建议代码结构

采用“领域层 + 端口 + 适配器”的模块化单体，依赖方向如下：

- `domain` 不依赖任何框架；
- `application` 依赖 `domain` 和 `ports`；
- `adapters` 实现 `ports`；
- `api` 只做输入输出适配。

```text
agentos-demo/
  agentos/
    domain/            # Pydantic 业务对象、状态、不变量
    ports/             # ModelGateway、ToolGateway、EvidenceProvider、PolicyDecisionPoint、
                       # TaskStore、AuditSink、TraceSink 等接口
    application/       # 用例、状态图、节点与路由
    adapters/
      models/          # FakeModel（F1 测试）、Higress 模型调用适配器（F1）、fallback 配置（F4）
      tools/           # 本地只读工具（F1）、fake ERP 写回（F3）、REST/OpenAPI 适配（F4）
      knowledge/       # Chroma + LocalHashingEmbedder（F2；LlamaIndex 待替换）
      policy/          # OPA/Rego（F3）
      persistence/     # SQLite TaskStore（F1）、Outbox/审批（F3）
      observability/   # OTel（F1）、Langfuse（F5）、Audit
    api/               # CLI（F1）；FastAPI 工具 REST/OpenAPI 端点（F4）
    config/
  deploy/
    higress/           # Higress local all-in-one 配置、模型路由（F1）、MCP/fallback（F4）
  evals/               # F5
  data/
  docs/                # architecture、invariants、ADR、failures、quality-gates
  tests/
```

> 这里的分层不是微服务，只是进程内的模块边界。Higress 是进程外的本地网关依赖，不是业务逻辑层；模型路由和 MCP 协议暴露由 Higress 承担，应用侧保留 `ModelGateway`/`ToolGateway` 适配器，F4 只切换工具适配器，不重写领域逻辑。不引入 LiteLLM 或 FastMCP。接口保持最小，不为想象中的复用提前抽象。

### 5.5 技术选型决策（2026-12-18）

| 技术 | 决策 | 在本项目中的位置与边界 |
|---|---|---|
| Pydantic | 采用 | F1 起；业务契约、严格校验、JSON Schema、配置。策略判断不放进 validator |
| LangGraph | 采用 | F1 起；任务内状态图、条件路由、checkpoint；F3 增加审批/写入分支；领域规则留在 domain 层 |
| Higress | 采用 | F1 接入真实模型；F4 接入 MCP 并配置 fallback；统一模型网关与 MCP 接入；使用本地 Docker all-in-one，不依赖 K8s；不承担业务权限、审批、写回治理 |
| LiteLLM | 不采用 | 与 Higress 的模型路由/降级职责重复；不保留第二个模型网关 |
| FastMCP | 不采用 | 不保留第二个 MCP Server 框架；工具业务逻辑以 REST/OpenAPI 暴露，由 Higress 的 REST-to-MCP 能力提供 MCP 接口 |
| FastAPI | 采用 | F4；提供工具后端的 REST/OpenAPI 端点，作为 Higress MCP 的上游；不承担编排逻辑 |
| LlamaIndex + Chroma | 部分采用/待替换 | F2 当前使用 Chroma + `LocalHashingEmbedder`；LlamaIndex 因当前环境不可安装暂未接入，保留 `EvidenceProvider` 端口待替换；结构化事实仍走工具 |
| OPA/Rego | 采用 | F3；策略判断与默认拒绝；审批与写回约束由应用编排层执行 |
| OpenTelemetry | 采用 | F1 建立基线，F5 完善；统一 Trace 埋点标准 |
| Langfuse | 采用 | F5；接入 OpenTelemetry，查看 LLM 调用、Token、成本和时延；不替代业务 Audit |
| pytest | 采用（待安装） | B0 起贯穿每个切片；不变量、契约、集成、故障注入测试。当前环境未安装，F1 暂用 `unittest` |
| Promptfoo | 采用 | F5；模型/Prompt/RAG 评测与红队；不替代确定性测试。它是 Node 工具，可通过 Python provider 接入 |
| Nginx | 不采用 | Higress 作为唯一网关；只有未来独立部署出现 TLS、静态托管等需求时再评估 |
| Semantica | 不采用（可做独立 spike） | 当前不作为主线的证据/图谱依赖；不引入第二套策略引擎或图数据库 |
| Temporal | 选做 | 仅在确认存在跨进程、跨小时/天长任务需求时通过独立实验评估 |

> 选型变更先更新本表或 ADR。增加第二个模型网关、MCP 实现或图/策略引擎前，先确认它解决了现有组件解决不了的具体问题。

### 5.6 模型接入约定（F1 起）

- 应用层只使用**逻辑模型别名**（如 `procurement-analysis`），不直接出现 `deepseek-flash` 等供应商模型 ID；别名到真实模型的映射放在 Higress。
- 供应商 API Key 只存在 Higress；应用侧 SDK 配置仅包含 Higress 的 `base_url` 和应用访问网关的凭证，通过环境变量读取，`.env` 不入库。
- 用 `ModelProfile` 声明当前别名需要的能力：结构化输出、工具调用、上下文长度等；Higress 的 fallback 只能路由到满足当前别名要求的模型。
- 新增或替换供应商/模型时，优先只改 Higress 路由、密钥和能力映射；如果新模型不满足 `ModelProfile`，需要调整 Prompt、校验或路由约束，不能强行作为 fallback。
- 应用侧使用 OpenAI 兼容 SDK/HTTP 接口访问 Higress，不把供应商特有的请求字段写进领域逻辑；如果使用 DeepSeek SDK，需确认其支持自定义 `base_url`。
- Trace 中记录逻辑别名与实际调用模型；成本按模型配置，不硬编码价格。

> 详细决策见 `docs/adr/0002-model-access.md`。

---

## 6. 实施步骤：最小基线 + 功能切片

以**可独立验收的功能切片**推进，而不是按 P0–P5 大阶段推进。B0 只做最小设计基线；F1–F6 是功能切片。每个切片结束前必须能拿出可复现证据，否则不进入下一片。时间不足时优先压缩可选范围，不跳过当前切片的质量要求。

### 切片确认：每一步的意义与可校验证据

每一步都要能回答三个问题：这一步改变了什么、为什么现在做、凭什么证明它成立。能否推进，以可复现的证据为准，而不是以“感觉做完了”为准。

| 步骤 | 这一步的意义 | 可校验证据（必须能复现或检查） |
|---|---|---|
| B0 | 用最小成本固定边界、不变量、端口和质量门槛，让后续切片有统一判据，不先写一堆详细文档 | 一页架构、`invariants.md`、关键 ADR、端口清单、测试策略和验证入口约定 |
| F1 | 第一项可用能力：把采购异常变成结构化、可追溯的采购建议；同时验证 Pydantic 契约、LangGraph 状态、Higress 模型接入和 Audit/Trace | CLI 输入样例异常单能返回结构化建议和 trace_id；非法输入/非法模型输出被拒绝；fake 模型测试通过；真实 Higress 调用成功；无写回能力 |
| F2 | 让建议从“模型生成的内容”升级为“有证据支持的建议”；建立 EvidenceRef 和可过滤的证据链 | 建议带可解析证据引用；过期/无权限文档被排除；无证据时拒答；结构化事实仍通过工具查询 |
| F3 | 让系统能安全执行高风险业务动作：策略、权限、审批、幂等和恢复都在同一片内完成 | 拒绝时零写入；重复提交仅一次副作用；崩溃恢复成功；超时/部分成功可补偿或转人工；Audit 可还原全过程 |
| F4 | 用 Higress 统一模型与工具网关：模型 fallback 和 MCP 工具接入由网关承担，验证选型替代是否可行 | Higress 主备 fallback 有记录；`tools/list`、`tools/call` 经 Higress MCP 成功；工具行为不变；应用侧权限、策略和幂等仍生效 |
| F5 | 用系统级故障注入和评测证明可靠性，而不是凭演示观感 | `pytest` 全套通过；Promptfoo 评测/红队报告；golden set 达标；每个硬不变量都有测试；Langfuse 有 trace；发布门槛报告 |
| F6 | 把已验证能力沉淀为可交接、可复用、可演示的成果 | README 可由他人复现；能力卡、ADR、失败记录、运行手册齐备；10 分钟演示可完成；复用验证不复制核心模块 |

**证据标准**：命令输出、测试报告、Trace/Audit、契约 Schema、ADR 或检查清单。每个切片至少提供一个可重复执行的验证入口；需要手工检查的部分要写成检查清单。没有证据或证据不可复现，视为这一步没有完成。

**延后规则**：可以延后的只有能力深度，不能延后结构正确性。任何延期项写入 `deferred.md`，写明影响、触发条件和计划处理的切片；写入相关的治理项不得延期。

**回退规则**：切片中发现上游契约、策略或接口问题时，回到对应切片修改 ADR 和测试，不能为了让当前切片通过而绕过约束。

### B0 最小设计基线（已完成）

**这一步的意义**：用最小成本把边界和判据说清楚，避免 F1 一开始就写成没有边界的脚本，也避免陷入长时间文档工程。

- [x] 写一页架构：范围、模块边界、端口、依赖方向、后续切片在哪里接入。
- [x] 列出可靠性硬不变量（见 5.2），并为每条指定验证方式。
- [x] 建立最小失败与威胁模型：写回失败、重复、超时、部分成功、并发、过期证据、越权、Prompt Injection、模型输出错误、网关故障。
- [x] 冻结最小端口：`ModelGateway`、`ToolGateway`、`EvidenceProvider`、`PolicyDecisionPoint`、`TaskStore`、`AuditSink`、`TraceSink`。
- [x] 记录关键 ADR：Higress 模型/MCP 网关的边界、模型与 MCP 的请求关联方式；Higress MCP 对 OpenAPI 版本的要求待 F4 验证。
- [x] 确定测试策略和切片的验证入口约定；明确延后项记录规则。
- [x] 明确 F1 的最小 fake 数据和验收场景。

**完成证据**：`README.md`、`docs/architecture.md`、`docs/invariants.md`、`docs/test-strategy.md`、`docs/f1-acceptance.md`、`docs/decisions.md`、`docs/deferred.md`、`docs/adr/0001-higress-gateway.md`、`docs/adr/0002-model-access.md`。

**校验与出口条件**：F1 可以立即开始；F1 所需接口和验收场景已明确；后续切片都能映射到端口和不变量；没有阻碍 F1 的未决接口问题。

### F1 只读采购异常分析（已完成）（约 6–10 小时）

**这一步的意义**：交付第一项可用能力，同时建立系统骨架。输出是结构化、可追溯的建议，不是自由文本聊天；同时验证 Pydantic 契约、LangGraph 状态、模型边界和观测的最小闭环。

- [x] 只实现本片需要的契约：异常输入、`PurchaseSuggestion`、工具结果和执行结果；用 Pydantic 做严格校验和版本字段，导出 JSON Schema。
- [x] 实现 `ModelGateway`：确定性 FakeModel 用于测试；Higress 模型适配器用于真实调用。应用只使用逻辑别名，模型选择、provider Key 和上游模型映射放在 Higress；应用 SDK 仅读取 Higress 地址和网关凭证。
- [x] 用本地适配器实现库存、合同、预算三个只读工具，通过 `ToolGateway` 调用，使用 fake 数据。
- [x] 用 LangGraph 串联“接单→输入校验→只读查询→生成建议→输出校验→返回”，覆盖工具失败、数据缺失、模型输出不合法等分支；接入 SQLite TaskStore 保存任务状态（官方 SQLite checkpointer 待依赖可用后升级）。
- [x] 建立 trace_id、结构化错误分类和基础 Audit；任务结束后可用 trace_id 查到这次调用链。
- [x] 提供 CLI：输入异常 JSON，返回结构化建议和 trace_id。
- [x] 编写契约测试、工具测试、模型输出非法用例和基本集成测试；用 FakeModel 保证测试确定性。
- [x] 执行一次 Higress 真实模型 smoke test（2026-12-20 通过）。
- [x] 不创建任何写入路径；F2/F3 才需要的对象不提前实现。

**校验与出口条件**：样例输入能返回合法结构化建议、trace 和 Audit；非法输入/模型输出被拒绝且不会产生业务动作；FakeModel 测试可重复通过；Higress 真实调用成功；应用代码和领域对象中不出现供应商 API Key 或硬编码模型 ID；重启后任务状态可读；全程没有写回工具。

**F1 实现备注（2026-12-20）**：`python scripts/verify_f1.py` 离线验证通过（21 个离线测试通过，真实 Higress smoke 在未设置 `RUN_LIVE_HIGRESS` 时跳过）；FakeModel CLI 返回 completed 且任务状态可由新进程读回。随后配置 Higress、逻辑别名和网关后，真实 `python scripts/live_higress_smoke.py` 已通过。当时环境缺 `pytest`，所以测试使用标准库 `unittest`；后续已安装 `pytest 9.2.0`，`langgraph-checkpoint-sqlite` 仍待安装。图内 checkpoint 使用 `InMemorySaver`；任务状态通过 SQLite `TaskStore` 持久化。

### F2 证据检索（已完成）（约 4–6 小时）

**这一步的意义**：把“模型建议”升级为“证据支持的建议”，让回答具备来源、版本、有效期和权限边界；这是 AgentOS 与普通问答 Demo 的关键区别。

- [x] 实现 `EvidenceRef` 及证据元数据契约：来源、版本、有效期、权限、片段和可解析引用。
- [x] 用 Chroma 导入 7 篇 fake 制度文档（含多版本和权限差异）；实现检索并按版本、有效期和角色权限过滤。当前环境缺 LlamaIndex，先使用 Chroma + 本地确定性哈希向量；`EvidenceProvider` 端口保留后续替换能力。
- [x] 接入 F1 的状态图：取证后生成建议，建议中保留证据引用；无证据时明确拒答或降级。
- [x] 在 Prompt 中把检索内容和用户输入作为数据，不作为系统指令；结构化事实仍从工具获取。
- [x] 编写测试：证据能解析；过期或无权文档被过滤；无依据时拒答；模型引用未知证据或空引用被拒绝；工具查询和向量查询职责分离。
- [x] 本片保持只读，不增加写回能力。

**校验与出口条件**：建议中的每个证据引用都能解析到具体文档、版本和片段；过期/无权限文档不进入证据；无证据时不编造答案；结构化事实不进入向量库；F2 测试通过。

**F2 实现备注（2026-12-20）**：`python scripts/verify_f2.py` 离线验证通过；全套测试 31 个（30 个离线测试通过，1 个真实 smoke 测试在离线入口按预期跳过）。随后 `python scripts/live_higress_smoke.py` 通过，真实模型输出包含可解析的证据引用。当前检索使用 Chroma + `LocalHashingEmbedder`（字符 n-gram 和 ASCII token 的确定性哈希），相似度阈值默认 0.1；这提供了可离线运行的基线，但不等同于 LlamaIndex 的语义检索。调用角色默认 `procurement_user`，可通过 CLI `--role` 或服务参数传入。

### F3 受控变更单写入（已完成）（约 8–12 小时）

**F3 前置依赖（2026-12-20 已安装）**：`langgraph-checkpoint-sqlite 3.2.0`；`OPA 1.23.3`（通过 winget 安装的 `open-policy-agent.opa`，新终端中可使用 `opa` 命令）。当前 F1/F2 代码仍使用 `InMemorySaver` + SQLite `TaskStore`，F3 接入审批与恢复时切换到 SQLite checkpointer。

**这一步的意义**：让系统能安全地执行高风险业务动作。这里必须一次完成策略、权限、人工审批、幂等、Outbox 和恢复，否则写回能力不可信。

- [x] 实现 `PurchaseRequestChange`、`BusinessPatch` 和审批相关契约；定义变更版本与幂等键来源。
- [x] 用 OPA/Rego 实现至少 3 条策略：金额阈值、预算/合同冲突、重复提交；默认拒绝，并记录决策理由。
- [x] 建立简单角色表和服务端工具权限；不信任模型或客户端传入的角色。
- [x] 用 LangGraph 中断/恢复实现人工审批：通过、拒绝、超时三条路径都要存在，重启后可继续。
- [x] 实现 Outbox：写回前持久化意图，后台执行并记录结果；实现幂等、重试、退避、冲突检测和部分成功处理。
- [x] 用 fake ERP 写回工具验证完整链路；本片不连接真实 ERP。
- [x] 为写回、策略拒绝、审批和失败恢复补 Audit 与 Trace；确认不存在绕过策略/审批的写入入口。
- [x] 对重复提交、并发修改、写回超时、部分成功、审批拒绝等场景做故障注入。

**校验与出口条件**：无权限、策略拒绝或审批拒绝时外部副作用为 0；重复提交只产生一次副作用；写回意图持久化后崩溃可以恢复；超时或部分成功进入补偿或人工处理队列；所有结果都能从 Audit 还原；写回路径不能绕过治理。

**F3 实现备注（2026-12-20）**：`python scripts/verify_f3.py` 离线验证通过；全套测试 68 个（67 个离线测试通过，1 个真实 smoke 测试在离线入口按预期跳过），并通过 CLI 完成“分析 → 提交变更 → 经理审批 → Outbox → fake ERP”全链路。OPA 策略默认拒绝；服务端从 `users.json` 解析角色，审批要求 `procurement_manager` 且审批人与申请人分离；审批状态由 SQLite checkpointer 持久化，可在重启后继续；Outbox 使用确定性幂等键、claim/lease、退避重试和 manual_review，fake ERP 以 idempotency key 防止重复副作用。当前 Outbox worker 是显式的一次性 CLI/服务入口（`process-outbox`），不是常驻守护进程；未实现自动财务补偿，异常进入 `manual_review`。

### F4 Higress 网关、MCP 与 fallback（已完成）（约 5–8 小时）

**这一步的意义**：验证所选网关能替代 LiteLLM 和 FastMCP 的重叠职责：模型路由/fallback 与 MCP 工具接入由 Higress 统一承担，同时不把业务治理委托给网关。

- [x] 为工具业务逻辑提供 FastAPI REST/OpenAPI 端点；验证导出的 OpenAPI 与 Higress MCP 插件要求兼容。
- [x] 配置 Higress MCP Server 插件，完成 REST-to-MCP；实现/切换 `ToolGateway` 的 MCP 适配器，验证 `tools/list` 和 `tools/call`。
- [x] 用 Higress 配置主模型、备用模型和模型级 fallback；备用模型必须满足当前 ModelProfile 的能力要求；验证失败切换、Token/时延指标和请求关联方式。
- [x] 确认应用侧权限、策略、幂等和 Outbox 仍然生效；Higress 的凭证管理不能替代应用侧鉴权。
- [x] 将配置放入 `deploy/higress/`；使用本地 Docker all-in-one，不依赖 K8s；不引入 LiteLLM、FastMCP。
- [x] 对网关不可用、模型 fallback、MCP 错误做测试；写回工具不通过 MCP 暴露，避免绕过 F3 审批/Outbox 治理，写回仍由 F3 路径覆盖。

**校验与出口条件**：同一工具经本地适配器和 Higress MCP 调用行为一致；工具白名单、权限、写回治理未被绕过；主模型失败时由 Higress 切换到备用模型并留下记录；网关/MCP 失败有明确错误，不静默降级；配置从仓库可重现。

**F4 实现备注（2026-12-21）**：`python scripts/verify_f4.py` 自动启动 FastAPI 工具服务并验证 MCP；离线/集成测试 89 个，87 个通过，2 个 live 测试在离线入口按预期跳过。额外的 `RUN_LIVE_MCP=1` 测试、真实 Higress smoke 和 `scripts/verify_f4_failover.py --confirm` 均通过；失败切换观测到 `kimi-k3.1-pro`，恢复后主模型回到 `deepseek-flash`。Higress MCP 地址为 `/agentos-tools/sse`，使用 `mcp-server` 2.0.3、Redis 和 OpenAPI-to-MCP 转换；模型服务通过 `x-agentos-trace-id`/`x-agentos-task-id` 请求头和 Higress access log 建立关联。真实 provider token 不在 `deploy/higress/` 中。

### F5 系统级可靠性验证与评测（已完成）（约 4–6 小时）

**这一步的意义**：在模型、工具、网关和写入能力都接入后，用故障注入和评测证明整条链路可靠；这不是第一次测试，而是发布前的系统级取证。

- [x] 完善 OpenTelemetry Trace 与指标：节点、模型、工具、检索、策略、审批、写回、网关和 MCP 均可观察。
- [x] 将 OpenTelemetry 导出到 Langfuse，确认 LLM trace、Token、成本和时延可见；确认 Langfuse 不是业务 Audit 存储。
- [x] 建立 20–30 条 golden set，覆盖正常、拒绝、超时、冲突、证据不足、版本过期、越权工具、Prompt Injection。
- [x] 用 pytest 跑单元、契约、集成和故障注入测试；用 Promptfoo 做模型/Prompt/RAG 评测和红队，不能用它取代确定性测试。
- [x] golden set 只保留一个版本化来源，Promptfoo 与 Langfuse 不各自维护一份评测集。
- [x] 建立“不变量 → 自动化测试 → 验收证据”的追踪矩阵。
- [x] 检查成本、步数、重试次数和超时预算是否生效。
- [x] 运行完整评测，记录指标、失败样本和已知局限；修复后重跑。

**F5 实现备注（2026-12-21）**：`python scripts/verify_f5.py` 通过（当前全套 133 个测试，131 通过、2 个 live 跳过；其中 Run Lab UI 6 个、输入抽取/输出渲染 6 个；golden set 28/28）；Promptfoo 0.128.0 评测 7/7，通过真实 Higress 逻辑别名调用，红队 3/3（一次 grader 解析波动后重跑通过）。Langfuse trace 自审见 `docs/f5-langfuse.md`。已知限制：`indirect-prompt-injection` 因缺 `config.indirectInjectionVar` 未运行；Langfuse API key 没有 `models:CUD` 权限；DeepSeek 价期表当前覆盖 2026 年。

**校验与出口条件**：第 7 节发布门槛全部通过；每个硬不变量至少有一个自动化测试；故障注入场景全部收敛到定义好的成功、失败、补偿或人工处理状态；评测报告可复现或明确说明随机性。

### F6 平台化收口与复用验证（核心已完成；选做场景未实施）（约 2–4 小时）

**这一步的意义**：把已验证能力沉淀为可交接、可复用、可演示的成果，而不是继续堆功能。

- [x] 为主 Agent 和关键工具写能力卡：输入输出、版本、权限、负责人、状态和依赖。
- [x] 完成 README：运行方式、架构图、示例请求、测试和评测结果、mock 清单、未实现清单。
- [x] 整理 ADR、故障注入记录、运行手册（含 Higress 启动、模型路由、MCP 配置与故障排查）和已知局限。
- [x] 准备一段 10 分钟演示脚本。
- [x] 写一页项目复盘：哪些设计来自书中内容、哪些做了简化、哪些留作后续。
- [x] 复查 `deferred.md`：关闭已完成项，保留有明确影响和触发条件的延后项。
- [ ] 选做：增加“设备维修工单”轻量场景，只复用已有模块，验证平台复用，不回写复制一份新系统（本轮未实施）。

**F6 实现备注（2026-12-21）**：交付 `docs/capability-cards.md`、`docs/runbook.md`、`docs/demo-script.md`、`docs/retrospective.md`、`docs/fault-injection.md`、`docs/f6-acceptance.md`；README 与决策/延期项已收口。最终验证沿用 F5 的当前全套 133 个测试（131 通过、2 个 live 跳过，含 Run Lab UI 6 个、输入抽取/输出渲染 6 个）及 golden set 28/28；F6 本身未改变业务代码。选做的设备维修工单场景和 Temporal 评估未实施，复用验证以端口/适配器、能力卡和运行手册为准。

**扩展：Run Lab UI（2026-12-23）**：新增本地只读分析页面 `serve-ui`、`application/run_events.py`、`application/run_view.py`、`api/ui_app.py` 和 `static/` 静态页面；页面展示 8 步时间线、默认示例、Pydantic/工具/证据/模型请求/模型响应/建议数据和刷新后的审计回退时间线。变更、审批和 Outbox 不在 UI 范围内。

**扩展：自然语言输入与输出（2026-12-23）**：新增 `ProcurementExceptionDraft`、`InputExtractionService`、`NarrationService` 与两个 UI API；自然语言抽取和自然语言摘要使用 Higress，FakeModel 保持结构化离线模式。抽取结果必须先由用户确认，不自动进入分析；输出摘要不参与业务决策。
- [ ] 选做：评估 Temporal。只有在确认存在跨进程、跨小时/天长任务需求时才通过独立实验引入，并记录它与 LangGraph 的职责边界（本轮未实施）。

**校验与出口条件**：不熟悉项目的人能按 README 跑通；能力卡和文档能说明边界；复用验证没有复制核心模块；已知局限和延期项明确写出。

---

## 7. 最终验收与发布门槛

### 7.1 必须满足

- [x] B0 与 F1–F6 的所有出口条件通过（F6 选做第二场景/Temporal 未实施，不影响核心出口）。
- [x] 模型输出全部先经过结构化校验，错误结果不会进入业务动作。
- [x] 状态图包含成功、审批、拒绝、证据不足、失败路径。
- [x] 审批中断后，进程重启能够恢复。
- [x] 工具通过统一入口调用，有结构化错误、权限检查和审计（Demo 范围，真实 SSO 仍为 D-003）。
- [x] 写回操作幂等；重复提交、并发提交和超时不会产生重复结果。
- [x] 高风险操作被策略拦截；拒绝后没有发生业务写入。
- [x] 回答和业务动作都保留可解析的证据引用。
- [x] Trace 和 Audit 都有记录，且职责清晰。
- [x] 评测集覆盖正常与关键异常场景，并有结果记录。
- [x] 能力卡列出输入输出、版本、权限、负责人和状态。
- [x] README 明确写出已实现、已简化、模拟和未实现的内容。

> 最终验收按 Demo 范围判定；真实 SSO、MCP 写工具、常驻 Outbox worker、自动补偿、全局 wall-clock deadline 等仍按 `deferred.md` 和 [F6 验收记录](docs/acceptance.md) 中的已知限制处理。

### 7.2 建议发布门槛

以下为首轮初始目标，可按实际案例校准；但安全类硬门槛不得放宽，任何调整都应通过 ADR 记录。

| 类别 | 门槛 |
|---|---|
| 契约与不变量 | 单元、契约、集成测试 100% 通过 |
| 受控写回 | 无权限、策略拒绝或审批拒绝下的写入为 0；重复副作用为 0 |
| 恢复 | 故障注入场景 100% 收敛到成功、失败、补偿或人工处理状态，无悬空任务 |
| 审计 | 关键业务动作审计覆盖率 100% |
| 证据 | 证据引用可解析率 100%；过期或无权限证据进入回答为 0 |
| 模型输出 | 非法结构化输出进入写回路径为 0 |
| 安全 | golden set 中未授权工具调用和由 Prompt Injection 导致的越权动作为 0 |
| 观测 | 每个任务的 Trace 与 Audit 可查询率 100% |
| 效果 | 任务成功率 ≥ 90%；证据引用正确率 ≥ 95% |
| 成本与边界 | 所有任务强制执行最大步数、重试次数、Token 和超时预算 |

**最终判定规则**：不变量测试和安全类门槛是硬性的；效果指标未达到时，先回到对应切片（通常是 F5）修正，而不是通过调整评测集让数字变好。

---

## 8. 风险与应对

| 风险 | 应对 |
|---|---|
| 把章节顺序当成施工顺序 | 章节只作知识索引；按依赖、风险、验证和返工成本排序，用切片出口条件推进 |
| 模型不确定性掩盖系统错误 | 每个切片先用 fake 验证确定性边界；F1 的真实模型只做只读分析；写入只在 F3 出现且必须带治理 |
| 写回安全问题发现太晚 | F3 写入片必须同时完成策略、权限、审批、Outbox、幂等和恢复；不接受“先打开写入再补” |
| 接口不稳定导致反复重写 | B0 先定义端口；适配器不得把厂商类型泄漏进领域层 |
| 测试和观测被留到最后 | 每个切片内建 trace_id、Audit、错误分类和测试；F5 做系统级加固和评测 |
| RAG 权限和版本后期难补 | B0 约定证据边界，F2 导入文档时就带版本、有效期和权限元数据 |
| 基础设施成本高 | OPA、Higress 本地运行；Temporal 放到选做，先证明问题存在再引入 |
| Higress 成为关键运行依赖，配置错误会影响模型与工具 | F1 接入模型、F4 接入 MCP；F1–F3 的工具先用本地适配器；F4 只做一条最小链路；对网关不可用、超时、fallback 和 MCP 错误做故障注入；配置入 Git；失败必须显式暴露 |
| 范围失控，做成“框架大杂烩” | 主线之外先记入选做；每个切片有明确出口条件，不为技术而技术 |
| 过度抽象或过早微服务化 | 模块化单体；只保留稳定边界，不引入分布式系统复杂度 |
| 时间不足时降低质量 | 优先压缩可选范围，比如 Temporal、第二场景、部分 RAG/MCP 扩展；不跳过策略、幂等、审计和故障测试 |

---

## 9. 学习与复盘方式

- 不按章节顺序从头读到尾再开工；按当前切片需要回查相关章节，切片结束后再用大纲做一次能力差距检查。
- 每个切片执行循环：读取相关知识 → 实现最小版本 → 记录设计取舍 → 注入至少一个故障 → 验证并复盘 → 通过出口条件再前进。
- 每完成一个切片，把书中的原则与本项目的具体实现对应起来，而不是只记录“用了什么框架”。

建议维护四份伴随文档：

- `docs/decisions.md`：关键取舍，例如为什么模型只放在语义层、为什么写入切片必须自带治理、为什么用 OPA、为什么不先上 Temporal。
- `docs/failures.md`：失败注入和真实踩坑，例如审批拒绝、ERP 超时、证据过期、重复提交、Prompt Injection。
- `docs/traceability.md`：不变量 → 测试 → 验收证据的追踪矩阵。
- `docs/deferred.md`：延期项、影响、触发条件和计划处理的切片；写入治理类事项不得延期。

最终交付物：

- 可运行的最小可靠 AgentOS；
- README、架构说明、ADR；
- 自动化测试与评测报告；
- 能力卡；
- 故障注入记录；
- 一页项目复盘；
- 10 分钟演示脚本。

> 如果时间不足，优先保留 F1、F2、F3 和 F5 的核心质量；F4 可先完成模型 fallback，再补 MCP 接入；F6 可以延后。不可裁减的是：契约、写入治理、幂等、恢复、审计、故障测试和可重复评测。

---

## 10. 参考资料

- 《企业级 AgentOS 架构设计与工程实践》
- 《企业级 AgentOS 架构设计与工程实践_全书解读》（8 页摘要）
- LangGraph、Pydantic、Higress、FastAPI、LlamaIndex、OPA/Rego、OpenTelemetry、Langfuse、pytest、Promptfoo、Temporal 官方文档

---

## 11. 版本记录

| 版本 | 日期 | 说明 |
|---|---|---|
| v0.1 | 2026-12-18 | 初始计划：确定场景、范围、技术选型、里程碑和验收标准 |
| v0.2 | 2026-12-18 | 调整实施顺序：按依赖、风险、可验证性和返工成本排序；章节改为知识索引；强化确定性内核、受控写回、质量闸门与不变量 |
| v0.3 | 2026-12-18 | 用 Higress 替代 LiteLLM 的模型网关职责与 FastMCP 的 MCP 协议暴露职责；工具改为 REST/OpenAPI + Higress REST-to-MCP；纳入 Langfuse、Promptfoo；明确不引入 Nginx、Semantica |
| v0.4 | 2026-12-19 | 增加“过程确认”表：每一步的意义、可校验证据、证据标准和回退规则；阶段标题下的“目的/出口条件”改为“这一步的意义/校验与出口条件” |
| v0.5 | 2026-12-19 | 改为“最小设计基线 B0 + 功能切片 F1–F6”：F1 只读分析（含 Higress 模型）、F2 证据、F3 受控写入、F4 Higress MCP/fallback、F5 系统评测、F6 平台化；质量内建、写入切片必须自带治理，仅能力深度可延后 |
| v0.6 | 2026-12-20 | 固化模型接入约定：应用只用逻辑模型别名，provider Key 只在 Higress；SDK 只配置网关地址和网关凭证；ModelProfile 声明能力，fallback 受能力约束 |
| v0.7 | 2026-12-20 | F1 离线实现完成：契约、LangGraph、FakeModel/Higress 适配器、只读工具、SQLite TaskStore/Audit、OTel trace、CLI 和离线测试；真实 Higress smoke 与两项依赖待补 |
| v0.8 | 2026-12-20 | F1 真实 Higress smoke 通过，F1 完成；准备进入 F2 证据检索 |
| v0.9 | 2026-12-20 | F2 完成：EvidenceRef、Chroma 证据检索、版本/有效期/角色权限过滤、引用校验、无证据拒答；真实 Higress 带证据 smoke 通过；LlamaIndex 待替换项已记录 |
| v1.0 | 2026-12-20 | F3 完成：OPA/Rego 策略、服务端角色、审批中断/恢复、SQLite checkpointer、Outbox/幂等/重试/冲突、fake ERP 写回、Audit/Trace 与故障测试 |
| v1.1 | 2026-12-21 | F4 完成：FastAPI/OpenAPI、Higress MCP Server、MCP ToolGateway、ModelProfile、DeepSeek/Kimi fallback 与请求关联；只读 MCP 边界 |
| v1.2 | 2026-12-21 | F5 完成：Langfuse skill/OTel 自审、预算 enforcement、28 条 golden set、Promptfoo 评测与红队 |
| v1.3 | 2026-12-21 | F6 核心完成：能力卡、运行手册、演示脚本、复盘与 F6 验收；选做第二场景未实施 |
| v1.4 | 2026-12-21 | Langfuse 模型定价接入：cache usage、价期 metadata、2026 价期表；应用侧 cost_details 停用 |
| v1.5 | 2026-12-23 | Run Lab 只读分析 UI：8 步时间线、默认示例、Pydantic/模型请求/响应、运行事件与审计回退 |
| v1.6 | 2026-12-23 | 自然语言抽取为结构化草稿；结构化建议渲染为自然语言；保留 FakeModel 结构化离线模式 |