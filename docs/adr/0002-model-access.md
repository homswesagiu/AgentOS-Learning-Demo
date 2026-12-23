# ADR 0002：模型接入、逻辑别名与 API Key 分层

- **状态**：Accepted
- **日期**：2026-12-20
- **相关**：学习计划 5.6、F1；ADR 0001

## Context

当前主场景使用 DeepSeek Flash（`deepseek-flash`）作为上游模型。后续可能：

- 替换主模型；
- 增加其他供应商的模型 API；
- 为不同业务用途配置不同模型；
- 增加 fallback 和模型对比评测。

目标是尽可能减少后续切换模型时的应用代码修改，同时不让 provider Key 泄漏到应用、领域对象或仓库中。

## Decision

1. **应用只使用逻辑模型别名**
   - 当前别名：`procurement-analysis`。
   - `deepseek-flash` 是 Higress 的上游模型配置，不是应用代码中的模型 ID。
   - 别名到上游模型的映射由 Higress 负责。

2. **API Key 分层**
   - DeepSeek 的 provider API Key 只存在 Higress。
   - 应用 SDK 只配置 `HIGRESS_BASE_URL` 和 `HIGRESS_API_KEY`；后者是访问网关的凭证，不是 DeepSeek Key。
   - `.env` 不入库；提供 `.env.example`；日志中不输出凭证。

3. **ModelProfile 声明能力要求**
   - `procurement-analysis` 至少声明：结构化 JSON 输出、足够的上下文长度。
   - 未来若使用模型驱动工具调用，再增加工具调用能力要求。
   - Higress 的 fallback 只能指向满足当前 ModelProfile 的模型；不满足能力的模型不得作为该别名的 fallback。

4. **应用侧接口**
   - 优先使用 OpenAI 兼容 SDK/HTTP 客户端访问 Higress。
   - 如果使用 DeepSeek SDK，必须确认其支持自定义 `base_url`；否则仍通过 OpenAI 兼容接口调用。
   - 不把 provider 专属字段写进领域逻辑。

5. **可观测与成本**
   - Trace 中记录逻辑别名和实际调用的模型。
   - 成本按模型配置，不硬编码价格；若需要按任务归因，从响应 usage 或网关指标中记录。

6. **后续新增模型**
   - 若新模型满足 `procurement-analysis` 的 ModelProfile，新增/替换 provider 只需改 Higress 配置并重跑 smoke/eval。
   - 若不满足能力要求，需要调整 Prompt、校验或路由约束；这不是单纯配置问题。

## Consequences

正向：

- 应用代码不依赖 DeepSeek SDK 或 DeepSeek Key；
- 模型供应商变化主要发生在 Higress；
- 可以通过逻辑别名保持领域逻辑稳定；
- 评测可以比较不同上游模型，而不改业务代码。

代价与约束：

- 应用多一层网关凭证管理；
- 代理/网关必须支持 OpenAI 兼容接口或提供等价适配；
- 模型能力差异可能要求 prompt 调整和评测更新；
- fallback 配置必须受 ModelProfile 约束，否则可能出现“调用成功但输出不可用”。

## Alternatives considered

- **应用 SDK 直接连 DeepSeek，Key 配在应用**：F1 更快，但绕过 Higress，后续需要重写，Key 暴露面更大；不采用。
- **LiteLLM 作为应用侧网关**：与 Higress 重复；不采用。
- **每个 provider 一套 SDK**：应用和领域逻辑会被供应商绑定；不采用。

## Open issues

- 确认 `deepseek-flash` 的实际上游模型 ID 和当前供应商/接入方式。
- 确认 `procurement-analysis` 的完整 ModelProfile 和 fallback 候选模型。
- 确认 Higress 返回的实际模型字段、usage 字段及按任务成本归因方式。
- 确认应用访问 Higress 的凭证方案和本地密钥配置方式。