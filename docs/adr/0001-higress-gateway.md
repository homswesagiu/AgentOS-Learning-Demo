# ADR 0001：Higress 作为统一模型与 MCP 网关

- **状态**：Accepted
- **日期**：2026-12-20
- **相关**：学习计划 5.3、5.5；ADR 0002

## Context

项目需要一个模型统一入口和一个工具接入协议：

- 模型侧需要模型路由、fallback、Token/时延观测；
- 工具侧需要 MCP 接入，并保留工具白名单、参数校验、权限和审计；
- 当前是本地单场景 Demo，不能为了“企业级”引入多个职责重叠的网关；
- 已选择 Higress 替代 LiteLLM 与 FastMCP 中重复的功能。

直接方案的问题：

- LiteLLM 负责应用侧模型路由/fallback，若再上 Higress 会形成两套模型网关；
- FastMCP 负责 Python MCP Server 暴露，若再上 Higress MCP 会形成两套 MCP 入口；
- Nginx 是通用反向代理，不承担模型协议转换和 MCP 语义，当前本地单进程场景也不需要。

## Decision

1. **Higress 是本项目唯一网关**，使用本地 Docker all-in-one，不依赖 Kubernetes。
2. **模型接入**：F1 起应用通过 OpenAI 兼容接口访问 Higress；上游模型、provider API Key、模型映射和 fallback 配置在 Higress。
3. **工具接入**：F1–F3 先用本地适配器；F4 用 FastAPI 提供 REST/OpenAPI 工具端点，由 Higress MCP Server 插件完成 REST-to-MCP，应用通过 `ToolGateway` 的 MCP 适配器调用。
4. **不引入 LiteLLM、FastMCP、Nginx**。Higress 的认证/凭证管理不能替代应用侧权限、策略、审批和写回治理。
5. 配置放在 `deploy/higress/`，纳入版本库；真实密钥不入库。
6. 网关故障必须显式暴露，不静默降级。

## Consequences

正向：

- 模型和 MCP 入口唯一，避免重复建设；
- 工具业务逻辑与协议暴露分离，后续可以替换适配器；
- 模型/供应商变化优先通过配置完成，减少应用改动；
- 可以用同一网关验证模型 fallback 和 MCP 行为。

代价与风险：

- Higress 成为模型和工具调用的关键运行依赖；不可用时功能失败；
- 本地 Docker 的运行、配置和升级需要可重复管理；
- Higress 的 MCP 插件对 OpenAPI 版本和 Schema 有兼容性要求，需要在 F4 验证；
- 网关观测和应用 Trace 需要通过请求 ID 关联；
- Higress Console 不应暴露到公网。

## Alternatives considered

- **LiteLLM + FastMCP**：更贴近 Python 应用侧，但与本项目已选的 Higress 职责重复。
- **Nginx**：能处理通用反向代理/TLS，但不提供模型路由和 MCP 语义。
- **不使用网关，应用直接连 provider**：F1 实现更快，但会绕过选型验证，后续引入 Higress 时需要重写模型接入；不采用。

## Open issues

- F4 验证 Higress MCP 插件对 FastAPI 导出 OpenAPI 的版本要求与 Schema 兼容性。
- 本地 Higress 配置的版本固定与重现方式。
- 模型 fallback 的能力约束与网关请求 ID 关联方式。

## 参考

- [Higress 多模型代理](https://higress.cn/docs/ai/scene-guide/multi-proxy/)
- [Higress MCP Server 快速开始](https://higress.cn/docs/ai/mcp-with-sse/)