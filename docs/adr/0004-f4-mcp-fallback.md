# ADR 0004：Higress MCP Server、FastAPI 工具与模型 fallback

- 状态：Accepted
- 日期：2026-12-21
- 相关：[F4 验收记录](../acceptance.md)、[F4 配置](../../deploy/higress/README.md)、[架构说明](../architecture.md)

## 背景

F4 要将采购工具通过 FastAPI/OpenAPI 暴露，并由 Higress REST-to-MCP 转成 MCP 工具；同时验证模型主备切换。工具白名单、权限、写回治理仍必须由应用侧控制，不能因为网关配置而旁路。

## 决策

1. **工具服务使用 FastAPI/OpenAPI**：只读库存、合同、预算通过 FastAPI 暴露；OpenAPI 固定为 3.0.3，导出前把 Pydantic 数值型 `exclusiveMinimum` 归一化为 OpenAPI 3.0 形式，以兼容当前 Higress `openapiToMcpserver` 转换器。
2. **Higress 负责 MCP 托管与 SSE 会话**：启用 `mcpServer`，使用 Redis（本地 `higress-redis`）保存 MCP 会话；路由 `/agentos-tools` 通过 McpBridge registry 指向 `host.docker.internal:9000`，`mcp-server` 2.0.3 插件由 OpenAPI 转换配置生成。
3. **应用侧 MCP 适配器**：`McpProcurementToolGateway` 实现现有 `ProcurementToolGateway` 协议，运行时通过 `TOOL_BACKEND=local|mcp` 切换；MCP 错误显式映射为 Tool 错误。
4. **MCP 只暴露只读工具**：Inventory、Contract、Budget 进入 MCP；F3 的写回、审批、Outbox 不暴露给 MCP。写回仍走 `ChangeService`、审批图和 Outbox，防止外部模型通过 MCP 绕过审批。
5. **ModelProfile 运行时校验**：主模型与备用模型都必须声明并满足当前任务要求的能力；当前要求 `structured_output`、最低上下文长度和 fallback 约束。`HigressModelGateway` 只接受声明过的实际模型。
6. **主备模型明确映射**：主模型为 `deepseek-flash`，备用模型为 `kimi-k3.1-pro`；Kimi 使用官方 API 模型 ID，不能使用显示名。DeepSeek Flash 的 `temperature` 约束通过网关使用 `temperature=1.0` 处理。
7. **请求关联**：应用发送 `x-agentos-trace-id`/`x-agentos-task-id`，Higress access log 额外记录这两个字段；应用 OTel span 保留 token 使用量与耗时。
8. **配置与密钥分离**：`deploy/higress/` 只保存无密钥配置快照；provider token 和 `/data/secrets` 不进入仓库。

## 后果

- F4 具备可复现的 MCP 工具调用和主备切换验证。
- Redis 与 Docker 网络成为本地 MCP 的运行依赖；MCP 写工具如需开放，必须重新经过权限、策略、审批、幂等和 Outbox 验证。
- provider 返回的 `x-ds-trace-id`/`eo-log-uuid` 尚未回写到 OTel span，关联目前通过请求头和网关 access log 完成。