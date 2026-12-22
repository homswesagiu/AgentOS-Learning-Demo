# F4 Higress 本地配置

本目录保存 F4 的**无密钥** Higress 配置快照，便于复现 FastAPI → Higress REST-to-MCP 和模型 fallback。  
**不要**把 `/data/secrets`、`wasmplugins/ai-proxy.internal.yaml` 或任何 provider API Key 复制到此目录。

## 1. 当前本地结构

- Higress all-in-one 容器：`higress-ai-gateway`
  - 宿主 `8001 -> 8001`（控制台）
  - 宿主 `8090 -> 8080`（网关 HTTP）
- 宿主机 Higress 数据目录：`C:\Users\G5z7z\higress-data`（挂载到容器 `/data`）
- Redis：`higress-redis`，与 Higress 共同接入 Docker 网络 `agentos-f4`
- FastAPI 工具服务：宿主 `0.0.0.0:9000`
- Higress MCP SSE 地址：`http://localhost:8090/agentos-tools/sse`

本机环境已经应用以下配置。为了让新环境可复现，先创建 Redis 网络：

```powershell
docker network create agentos-f4
docker network connect agentos-f4 higress-ai-gateway
docker run -d --name higress-redis --restart unless-stopped --network agentos-f4 -p 6379:6379 redis:7-alpine
```

启动 FastAPI 工具服务：

```powershell
$env:PYTHONPATH = "src"
python -m agentos serve-tools --host 0.0.0.0 --port 9000 --public-base-url http://host.docker.internal:9000
```

## 2. 文件说明

| 文件 | 作用 |
|---|---|
| `agentos-tools.openapi.json` | 由 FastAPI 导出的 OpenAPI 3.0.3（已把 Pydantic 的数值型 `exclusiveMinimum` 归一化为 3.0 形式） |
| `agentos-mcp-server.internal.yaml` | `mcp-server` WasmPlugin，路由 `/agentos-tools`，工具由 OpenAPI 转换得到 |
| `agentos-mcp.internal.yaml` | Ingress 路由，目标为 McpBridge 服务 `agentos-tools.dns:9000` |
| `mcpbridge-default.yaml` | McpBridge registry 快照，包含 `agentos-tools -> host.docker.internal:9000` |
| `higress-config.mcp.patch.yaml` | 需要合并到 `configmaps/higress-config.yaml` 的 `mcpServer` 段 |
| `ai-route-router-test1.yaml` | 当前 AI 路由快照（主模型与 fallback 映射，无 provider key） |
| `model-mapper.internal.yaml` | 模型路由映射；主模型 `deepseek-flash`，fallback `kimi-k3.1-pro` |

`agentos-mcp-server.internal.yaml` 内的插件地址为：

```text
http://localhost:8002/plugins/mcp-server/2.0.3/plugin.wasm
```

MCP Server 的依赖版本为 Higress 镜像内置插件版本 `2.0.3`。

## 3. 策略与模型映射注意事项

- Higress 的 `ai-proxy` 配置中保存真实 provider token，因此本目录**不收录**该文件；请在 Higress 控制台或本地 `/data` 中配置 provider token。
- DeepSeek 主模型映射为 `deepseek-flash`，provider 的 `healthCheckModel` 也应为 `deepseek-flash`。
- Kimi fallback 的模型 ID 必须是 `kimi-k3.1-pro`，不能使用显示名 `"Kimi K3.1 Pro"`；provider 的 `healthCheckModel` 也应为 `kimi-k3.1-pro`。
- DeepSeek Flash 对 `temperature` 有约束，当前应用网关使用 `temperature=1.0`。
- 这两条映射与 `data/fake/model_profiles.json` 中的 ModelProfile 保持一致。
- 为实现应用与网关的请求关联，当前 `configmaps/higress-config.yaml` 的 `data.mesh.accessLogFormat` 额外记录：

```text
"agentos_trace_id":"%REQ(X-AGENTOS-TRACE-ID)%","agentos_task_id":"%REQ(X-AGENTOS-TASK-ID)%",
```

应用网关会把 `trace_id` 和 `task_id` 分别放入 `x-agentos-trace-id`、`x-agentos-task-id` 请求头。

## 4. 应用到本地 Higress

1. 备份 `C:\Users\G5z7z\higress-data`。
2. 把 `agentos-mcp.internal.yaml` 放入 `ingresses/`。
3. 把 `agentos-mcp-server.internal.yaml` 放入 `wasmplugins/`。
4. 把 `mcpbridge-default.yaml` 的内容合并进 `mcpbridges/default.yaml`，保留原有 provider registry。
5. 把 `higress-config.mcp.patch.yaml` 的 `mcpServer` 段合并进 `configmaps/higress-config.yaml` 的 `data.higress`。
6. 更新 AI 路由、model-mapper 和 provider 的模型映射；provider token 只在 Higress 内配置。
7. 重启 Higress 容器并等待插件/路由加载：

```powershell
docker restart higress-ai-gateway
```

当前环境的重要配置已经应用。验证入口见项目 README 和 [F4 验收记录](../../docs/f4-acceptance.md)。
