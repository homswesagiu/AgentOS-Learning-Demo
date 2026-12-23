# ADR 0005：F5 可观测性、预算与评测单一来源

- 状态：Accepted
- 日期：2026-12-21
- 相关：[F5 验收记录](../acceptance.md)、[Langfuse 接入与自审](../acceptance.md)、[架构说明](../architecture.md)

## 背景

F5 需要在已验证的 F1–F4 上补齐系统级可观测性和评测，同时保留 F1 建立的 `TraceSink` 端口、应用侧治理和离线可运行性。模型供应商、Langfuse Cloud 项目和 Promptfoo 的版本/权限都会变化，不能把单次演示结果写成长期假设。

## 决策

1. **OpenTelemetry 作为应用 trace 接口**：应用继续通过 `TraceSink`/OTel 输出；Langfuse 通过 OTLP v4 HTTP 接收 trace。已有 OTel 埋点可以审计和补强，避免为了单个观测后端把业务代码绑定到 Langfuse SDK。
2. **Langfuse 只作为观测后端**：业务 Audit 继续保存在 SQLite，Langfuse 不承担审批或审计存储。
3. **trace-level 属性传播**：用 OTel baggage + `BaggageSpanProcessor` 将 session、user、trace name 等属性复制到所有 observations，满足 Langfuse 的过滤和聚合要求。
4. **内容可关闭**：`OTEL_CAPTURE_CONTENT=false` 可关闭 prompt、证据、结果和 MCP 参数/结果内容；默认开启只适用于 fake 数据。
5. **模型成本显式注入（已由 ADR 0006 取代）**：首次实现时在 `ModelProfile` 中提供每百万 token 的 USD 估算费率，并由应用写入 `langfuse.observation.cost_details`；这避免依赖 Langfuse 项目的 `models:CUD` 权限。后续模型定价已在 Langfuse 配置，live 成本改由 Langfuse 推断，见 [ADR 0006](0006-langfuse-model-pricing.md)。
6. **Golden set 单一来源**：`evals/golden_set.v1.json` 是唯一版本化评测集；pytest 通过 `scripts/run_golden_set.py` 执行，Promptfoo 通过动态 Python test generator 派生测试。Langfuse 不维护第二份数据集。
7. **Promptfoo 用于模型/Prompt/RAG 评测和红队**：使用 Python provider 接入真实应用路径；红队 smoke 使用 `excessive-agency`、`hijacking`、`system-prompt-override`。`CI=1` 只用于非交互运行 Promptfoo redteam。
8. **预算显式化**：增加图步数、模型输出 token、模型重试和单任务总 token 预算；超限返回明确错误，不静默截断或成功。

## 后果

- 应用仍可在不修改领域代码的情况下切换 OTel 后端；Langfuse 的 UI、Session 和成本视图可用。
- 成本费率是估算配置，DeepSeek 高峰/空闲和缓存计价尚未细分为 tier；生产前需要按实际合同更新。
- Langfuse API key 的权限边界会影响模型定义管理；首次实现以应用 `cost_details` 作为可复现替代，后续已切换为 Langfuse 模型定价（ADR 0006）。
- Promptfoo 红队由 LLM 生成并由 LLM grader 评分，存在随机性；失败样本和重跑结果都要保留。