# 运行手册（Runbook）

适用版本：`0.1.0`，F6 收口时的本地 Demo 环境。本文只记录本地 Docker all-in-one 和 fake 适配器路径。

## 1. 前置条件

- Python 3.11+（当前开发环境 Python 3.12）
- Docker Desktop；本地 Higress 容器 `higress-ai-gateway`
- OPA：`opa version` 可用，或设置 `OPA_PATH`
- Node.js `^22.22.2 || ^24.15.0 || >=26`（Promptfoo 0.128.0；当前 Node 26.15.1）
- 可访问模型 provider 的网络（真实模型）；离线验证使用 FakeModel

安装项目及开发依赖：

```powershell
python -m pip install -e ".[dev]"
```

首次运行前复制配置，**不要提交 `.env`**：

```powershell
Copy-Item .env.example .env
```

## 2. 启动本地依赖

### 2.1 Redis 与 Higress 网络

当前环境已经创建 Docker 网络 `agentos-f4` 并连接 Higress/Redis。新环境可执行：

```powershell
docker network create agentos-f4
docker network connect agentos-f4 higress-ai-gateway
docker run -d --name higress-redis --restart unless-stopped --network agentos-f4 -p 6379:6379 redis:7-alpine
```

启动/重起 Higress：

```powershell
docker start higress-ai-gateway
docker restart higress-ai-gateway
```

Higress 端口：控制台 `localhost:8001`；网关 HTTP `localhost:8090`；HTTPS `8443`。本机 Higress 数据目录为 `C:\Users\G5z7z\higress-data`（挂载到容器 `/data`）。

### 2.2 FastAPI 只读工具服务（F4）

```powershell
$env:PYTHONPATH = "src"
python -m agentos serve-tools --host 0.0.0.0 --port 9000 --public-base-url http://host.docker.internal:9000
```

健康检查：`http://127.0.0.1:9000/health`。MCP SSE 入口：`http://localhost:8090/agentos-tools/sse`。没有启动 FastAPI 时，`verify_f4.py` 会自动启动它。

### 2.3 OPA

```powershell
opa version
```

默认策略目录为 `policies/`；`OpaPolicyDecisionPoint` 会查找 `OPA_PATH`、PATH 和 winget 安装目录。

## 3. 模型路由与 MCP 配置

无密钥配置快照在 [deploy/higress/README.md](../deploy/higress/README.md)。

- 主 provider 映射：`procurement-analysis -> deepseek-flash`
- fallback：`kimi-k3.1-pro`，主模型失败时触发
- DeepSeek/Kimi 的 provider key 只在 Higress 内配置
- MCP 插件：`mcp-server` 2.0.3，OpenAPI 3.0.3，工具白名单为 inventory/contract/budget
- 修改 AI 路由、model-mapper 或新增 MCP Ingress/WasmPlugin 后，重启 Higress；启动后等待几秒再发请求

## 4. 常用运行与验证

```powershell
$env:PYTHONPATH = "src"

# F5 离线测试 + 28 条 golden set
python scripts/verify_f5.py

# 真实模型 smoke
python scripts/live_higress_smoke.py

# F4 MCP live（需要 FastAPI 工具服务）
$env:RUN_LIVE_MCP = "1"
python -m pytest -q tests/test_live_mcp.py

# F4 fallback；会临时修改 Higress 配置并重启，脚本 finally 恢复
python scripts/verify_f4_failover.py --confirm

# Run Lab 本地只读分析 UI
python -m agentos serve-ui --host 127.0.0.1 --port 9100
```

Run Lab 的页面说明和接口见 [ui-run-lab.md](ui-run-lab.md)。

Promptfoo：

```powershell
cd evals
.\node_modules\.bin\promptfoo.cmd eval -c promptfoo.config.yaml --no-cache --no-share -o ..\var\promptfoo-results.json
$env:CI = "1"
.\node_modules\.bin\promptfoo.cmd redteam run -c redteam.config.yaml --no-cache --force -o redteam.generated.yaml
cd ..
```

Langfuse 配置和真实 trace 自审：

- `.env` 中设置 `LANGFUSE_HOST`/`LANGFUSE_BASE_URL`、`LANGFUSE_PUBLIC_KEY`（当前约定为 project id）、`LANGFUSE_SECRET_KEY`。
- 应用会自动派生 `.../api/public/otel/v1/traces` 和 v4 headers。
- 详见 [acceptance.md](acceptance.md)。模型价格在 Langfuse 的组织级/项目级 Models 中维护；DeepSeek Flash 需要 `input`、`input_cached_tokens`、`output` 和 `pricing_period` 条件 tier。

## 5. 故障排查

| 现象 | 检查/处理 |
|---|---|
| 403 `PermissionDeniedError` / 请求进 Jenkins | `.env` 的 `HIGRESS_BASE_URL` 指向 `8090`，不是 `8080` |
| 模型 404 | 路由 model match 是否匹配 `procurement-analysis`；不要用 `*` 前缀；fallback model 必须是 `kimi-k3.1-pro` 而不是显示名 |
| 模型 400 temperature | DeepSeek/Kimi 当前要求 `temperature=1.0`，应用网关已设置 |
| F4 `tools service did not become healthy` | 当前 Python 是否有 `fastapi`/`uvicorn`/`mcp`；查看 `var/f4-tool-service.log` |
| MCP SSE 能连但 POST 404 | 新 Ingress/WasmPlugin 可能未加载，重启 Higress 并等待插件初始化 |
| MCP 连接失败 | Redis 是否运行、网络 `agentos-f4` 是否连接、FastAPI 是否运行、`/agentos-tools` 路由是否存在 |
| 模型 401/403/5xx | provider token 只在 Higress；检查控制台/provider 配置；不要把网关日志中的 token 复制到仓库 |
| Langfuse 401 | secret 是否大小写正确且没有首尾空格；当前 `.env` 的 secret 需要小写；`LANGFUSE_PUBLIC_KEY` 是否符合当前 project-id 约定 |
| Langfuse 查不到 trace | 等 ingestion；旧 `/api/public/traces` 已移除，使用 `/api/public/v2/observations?traceId=...` |
| 成本显示为空 | 模型名是否匹配 Langfuse 模型定义；`input`/`input_cached_tokens`/`output` usage key 是否完全一致；`deepseek-flash` 是否带 `pricing_period` metadata；模型定义是否在正确 scope（组织/项目） |
| Promptfoo CLI 报 Node engine | 升级到 Promptfoo 要求的 Node；当前环境已升级到 26.15.1 |
| Promptfoo 安装报 `better-sqlite3`/Visual Studio | 优先使用兼容 Node 的预编译包并重试安装；避免强制从源码构建 |
| Promptfoo redteam 要求工作邮箱 | 非交互运行设置 `CI=1`；仅用于 local/CI 自动化 |
| redteam 某个 grader 响应无法解析 | 查看目标输出是否安全；这是 LLM grader 随机性，重跑并记录 eval ID |
| OPA 命令找不到 | 新开终端刷新 PATH，或设置 `OPA_PATH` |
| 运行时报缺 `opentelemetry-exporter-otlp-proto-http` | 在所用 Python 环境执行 `python -m pip install -e ".[dev]"` |

## 6. 安全与边界

- 不提交 `.env`、`/data/secrets`、provider token 或 Higress `ai-proxy` 原始配置。
- 当前 FastAPI/MCP 只读入口为本地无登录 Demo；生产化前必须接入认证和授权。
- `OTEL_CAPTURE_CONTENT=true` 只用于 fake 数据；真实数据应设为 `false` 或脱敏。
- 不连接真实 ERP；写回只到 fake ERP，Outbox 异常进入 `manual_review`。
- 详细已知限制见 [学习计划](../AgentOS-Demo-学习计划.md)、[F5 验收记录](acceptance.md) 和 [延期项](history.md)。