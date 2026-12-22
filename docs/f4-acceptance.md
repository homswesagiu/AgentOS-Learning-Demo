# F4 验收记录：Higress MCP、OpenAPI 与模型 fallback

- 状态：已完成
- 日期：2026-12-21
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[架构说明](architecture.md)、[F4 配置](../deploy/higress/README.md)、[ADR 0004](adr/0004-f4-mcp-fallback.md)

## 1. 目标

验证 Higress 能同时承担两类统一入口：

- 将 FastAPI/OpenAPI 暴露的采购工具转换为 MCP 工具，供应用和外部 AI 客户端调用；
- 对本项目逻辑模型别名执行主模型与备用模型路由，并在主模型失败时切换。

同时确认应用侧权限、策略、幂等、审批和 Outbox 不被网关替代；模型 provider 凭证仍只在 Higress。

## 2. 实现

### FastAPI/OpenAPI 工具服务

`python -m agentos serve-tools` 启动只读工具服务：

- `GET /tools/inventory`
- `GET /tools/contract`
- `GET /tools/budget`
- `GET /health`（不进入 OpenAPI）
- OpenAPI 版本设为 3.0.3；由于 Higress `openapiToMcpserver` 转换器不接受 OpenAPI 3.1 的数值型 `exclusiveMinimum`，导出前把该字段归一化为 OpenAPI 3.0 形式。

这些端点只包装 `ProcurementToolGateway` 的只读方法，不提供写回或审批端点。

### Higress MCP Server

- 启用 `higress-config` 的 `mcpServer.enable`，SSE 路径后缀为 `/sse`。
- Redis 使用容器 `higress-redis`，与 Higress 共同接入 Docker 网络 `agentos-f4`；当前地址为 `higress-redis:6379`。
- 新增 McpBridge registry：`agentos-tools` -> `host.docker.internal:9000`。
- 新增 Ingress：`/agentos-tools` 转发到 `agentos-tools.dns:9000`。
- 新增 `mcp-server` WasmPlugin 2.0.3，路由 `/agentos-tools`，工具配置由 `openapiToMcpserver.sh` 从 OpenAPI 生成。
- MCP SSE 地址：`http://localhost:8090/agentos-tools/sse`。
- `tools/list` 返回 `inventory`、`contract`、`budget`；`tools/call` 返回对应的采购快照。

### 应用侧 MCP ToolGateway

`McpProcurementToolGateway` 实现现有 `ProcurementToolGateway` 协议：

- 通过 MCP SSE 连接 Higress；
- `inventory`、`contract`、`budget` 与本地 JSON 适配器行为一致；
- 对 MCP 错误、无效 JSON、schema 不匹配显式抛出 Tool 错误；
- 运行时可通过 `TOOL_BACKEND=mcp` 或 CLI `--tool-backend mcp` 切换。

### ModelProfile 与 fallback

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

### 安全边界

- MCP 只暴露只读工具：`inventory`、`contract`、`budget`。
- F3 的写回、审批和 Outbox **不暴露为 MCP 工具**；仍由 `ChangeService`、LangGraph 审批和 F3 Outbox 治理路径执行。模型或外部 MCP 客户端不能通过新增 MCP 工具绕过审批。
- `deploy/higress/` 只包含无密钥配置；provider token、`/data/secrets` 和 `wasmplugins/ai-proxy.internal.yaml` 不入库。

## 3. 验证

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

## 4. 已知限制

- Redis 容器和 `agentos-f4` Docker 网络需要在运行 MCP 时保持可用；这是本地 all-in-one 环境的运行依赖，不是应用进程内依赖。
- FastAPI 工具服务和 `/agentos-tools` MCP 路由当前是本地 Demo 的无登录入口；生产化前需要接入调用方认证和只读工具授权。F3 写回仍由服务端角色、审批和 Outbox 门禁保护，且未暴露为 MCP 工具。
- 当前只通过 MCP 暴露只读工具；若未来需要外部 Agent 经 MCP 发起写回，必须新增受治理的 MCP 写工具并重新验证权限、审批、幂等和 Outbox。
- 当前请求关联采用请求头 + Higress access log；尚未把 provider 返回的 `x-ds-trace-id`/`eo-log-uuid` 回写到应用的 OTel span。
- Higress `ai-proxy` 失败日志可能包含已解析的 provider token；排障日志不得直接提交到仓库或公开分享。
- 真实 SSO、MCP 写工具、常驻 Outbox worker 和自动补偿仍是后续能力。
