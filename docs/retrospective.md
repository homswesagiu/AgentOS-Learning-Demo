# 项目复盘

## 结论

这个 Demo 用单场景跑通了 AgentOS 的最小可靠闭环：只读分析与证据检索、受控变更写入、Higress 模型路由/MCP、OpenTelemetry/Langfuse 观测，以及 pytest + golden set + Promptfoo 评测。它刻意没有做多 Agent、多租户、生产部署或真实 ERP 连接。

## 哪些设计来自书中原则

- **先契约、后 Prompt**：先用 `ProcurementException`、`PurchaseSuggestion`、`BusinessPatch`、Policy/Approval/Outbox 等契约固定边界，再让模型在受限 schema 内生成内容。
- **流程骨架不能完全交给模型**：LangGraph 固定分析节点、策略节点、审批中断和 Outbox 流程；模型只产出建议，不直接写业务系统。
- **默认拒绝与人工门禁**：OPA 默认拒绝；审批要求服务端角色和职责分离；模型无法调用写回/审批工具。
- **状态先于副作用**：变更单和 Outbox 在 SQLite 中先落状态；Outbox 通过幂等键、claim/lease、重试和人工队列处理失败。
- **证据可追溯**：检索结果带来源、版本、有效期、权限和 locator；模型引用必须可解析。
- **边界隔离**：ModelGateway、ToolGateway、EvidenceProvider、PolicyDecisionPoint、ErpGateway、ChangeStore、TraceSink 都是端口；Fake/Higress、本地/MCP、Chroma 等实现可替换。
- **可观测性不替代审计**：OTel/Langfuse 负责执行 trace、Token、成本和时延；业务 Audit 仍在 SQLite。
- **评测与确定性测试分离**：pytest 验证结构、状态和副作用；Promptfoo 验证 live 模型/RAG 和红队；golden set 只有一个版本化来源。

## 做了哪些简化

- 单场景、单用户流程；未实现多 Agent、多租户、生产级 HA/备份。
- 合同、库存、预算、ERP 和用户都是 fake；写入只到 fake ERP。
- 检索使用 Chroma + 本地哈希向量，未接 LlamaIndex。
- F3 的角色来自本地 `users.json`，`--actor` 是 Demo 入口，不是真实认证。
- Outbox worker 是一次性命令/服务入口，不是常驻调度器；异常进入 `manual_review`，无自动补偿。
- MCP 只暴露只读工具；写回、审批和 Outbox 仍走应用侧治理。
- Promptfoo 红队是 3 个插件的 smoke；`indirect-prompt-injection` 需要额外变量配置，未纳入。
- 成本由 Langfuse 模型定价计算；DeepSeek 已支持高峰/空闲和缓存命中/未命中，Kimi 缓存 TTL 计价尚未细分；价期规则表当前覆盖 2026 年。
- 预算覆盖图步数、模型输出/总 token、模型重试、外部调用超时、审批/Outbox；没有全局 wall-clock task deadline。

## 留作后续

- 真实 SSO 和 actor 身份绑定（D-003）。
- 常驻 Outbox worker、自动调度、人工重放和自动补偿（D-004）。
- 审批后重评合同/预算策略（D-005）。
- 如需外部 Agent 经 MCP 写回，新增受治理的 MCP 写工具并重新验证权限、审批、幂等和 Outbox（D-006）。
- 补 `indirect-prompt-injection` 的变量配置并扩大 Promptfoo 红队覆盖（D-007）。
- 环境可安装 LlamaIndex 后替换/补充当前检索基线（D-002）。
- 生产化前接入真实认证、真实 ERP/合同/预算系统；Langfuse 模型价格已配置，后续需按年维护价期表、按供应商合同更新价格。
- 设备维修工单第二场景为选做，本轮未实现；复用验证主要体现为端口、能力卡和运行手册，不复制核心模块。

## 可复核证据

- 测试与 golden set：`python scripts/verify_f5.py`、`var/f5-golden-set-results.json`。
- 真实模型：`python scripts/live_higress_smoke.py`。
- Langfuse 自审：[f5-langfuse.md](f5-langfuse.md)。
- F5 验收与失败样本：[f5-acceptance.md](f5-acceptance.md)。
- 故障注入：[fault-injection.md](fault-injection.md)。
- 运行/排障：[runbook.md](runbook.md)。
