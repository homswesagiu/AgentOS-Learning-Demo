# 决策索引

关键架构与实现决策记录为 ADR。变更决策时更新对应 ADR，而不是只改代码。

| ADR | 主题 | 状态 |
|---|---|---|
| [0001](adr/0001-higress-gateway.md) | Higress 作为统一模型与 MCP 网关 | Accepted |
| [0002](adr/0002-model-access.md) | 模型接入、逻辑别名与 API Key 分层 | Accepted |
| [0003](adr/0003-f3-write-governance.md) | F3 受控写入：OPA、服务端角色、审批、幂等与 Outbox | Accepted |
| [0004](adr/0004-f4-mcp-fallback.md) | F4：FastAPI/OpenAPI、Higress MCP 与模型 fallback | Accepted |
| [0005](adr/0005-f5-observability-evaluation.md) | F5：OTel/Langfuse、预算与 golden set 单一来源 | Accepted |
| [0006](adr/0006-langfuse-model-pricing.md) | 由 Langfuse 模型定价计算成本，cache usage 与价期 metadata | Accepted |

## 约定

- 影响端口、模型接入、网关边界、写入治理或依赖方向的变更，先写 ADR 再实现。
- ADR 只记录决策和权衡，不存放真实密钥。
- 尚未确定的事项列入“Open issues”，不得假装已经决定。