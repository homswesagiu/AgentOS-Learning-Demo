# F5 Langfuse 接入说明

本项目已安装 Langfuse Agent Skill，并将应用 OpenTelemetry trace 通过 Langfuse OTLP v4 端点导出。应用继续通过 `TraceSink` 端口输出 OTel，Langfuse 是观测后端，不是业务 Audit 存储。

## 1. 已安装的 skill

- 来源：<https://github.com/langfuse/skills>，路径 `skills/langfuse`
- 安装位置：`.dsh/skills/langfuse/`（只需 `SKILL.md` 与 `references/`）
- 安装日期：2026-12-21
- 已按照 `references/instrumentation.md` 和 Langfuse 的 “What does a good trace look like?” 检查现有埋点。

## 2. 凭证配置

在本地 `.env` 配置（不要把真实密钥提交到仓库）：

```dotenv
LANGFUSE_HOST=https://cloud.langfuse.com
LANGFUSE_PUBLIC_KEY=<your-project-id>
LANGFUSE_SECRET_KEY=<your-langfuse-secret-key>
# Optional if you keep a separate project id:
# LANGFUSE_PROJECT_ID=<your-project-id>
```

- `LANGFUSE_HOST` 也可写 `LANGFUSE_BASE_URL`；自托管时改为本地或内网地址。
- 当前 Langfuse SDK/文档约定把 **project id** 放在 `LANGFUSE_PUBLIC_KEY`；应用会把它作为 OTLP 的 `langfuse-project-id`。如果仍使用带 `pk-lf-` 前缀的旧 project API key，则请另设 `LANGFUSE_PROJECT_ID`。
- 设置 Langfuse host、secret key 和 project id 后应用会自动启用 OTLP trace 导出。
- 也可以使用通用 `OTEL_EXPORTER_OTLP_ENDPOINT` 和 `OTEL_EXPORTER_OTLP_HEADERS`；Langfuse v4 需要 `x-langfuse-ingestion-version=4`。
- `LANGFUSE_PUBLIC_KEY` 同时供 Langfuse CLI/SDK 读取数据使用；OTLP trace 写入使用 secret key 和 project id。

创建项目 API key 的入口：Langfuse 项目 → Settings → API Keys。Cloud 免费 Hobby 计划不要求信用卡，但以 Langfuse 当前价格页为准。

## 3. 当前埋点

- 根 trace：`procurement_analysis`，类型 `agent`，带 `langfuse.trace.name`、`langfuse.session.id`、任务 ID 和可选内容输入。
- 模型：`model.call` 类型 `generation`，记录模型名、prompt/completion/total token、缓存命中/未命中 usage、输入消息、输出消息、`reasoning_content`。
- 工具/检索/策略：`tool.*` 为 `tool`，`evidence.search` 为 `retriever`，`policy.evaluate` 为 `guardrail`。
- 网关/MCP：`gateway.request` 为嵌套 chain，`mcp.tools.call` 为 tool。
- 变更流程：`change.submit`、`change.approval`、`outbox.process` 使用 chain，并携带业务 actor/session 信息。
- 请求关联：应用发送 `x-agentos-trace-id`/`x-agentos-task-id`，Higress access log 同步记录。
- 敏感内容：`OTEL_CAPTURE_CONTENT=false` 时可关闭 prompt、证据、结果和 MCP tool 参数/结果的录入；默认仅对本地 fake 数据开启。
- 成本：**由 Langfuse 组织级模型定义推断**，应用不再写入 `cost_details`。应用上报互斥的 Langfuse usage bucket：
  - `input`：缓存未命中输入 token（DeepSeek `prompt_cache_miss_tokens`）；
  - `input_cached_tokens`：缓存命中输入 token（DeepSeek `prompt_cache_hit_tokens`）；
  - `output`：输出 token；
  - `total`：总 token。
  - generation 还会写入 `langfuse.observation.metadata.pricing_period`：`peak` 或 `offpeak`。Langfuse 的 `deepseek-flash` 默认 tier 使用高峰价，`Offpeak` tier 通过 `pricing_period=offpeak` 选择低峰价。
  - 官方价格按 2026-12-21 的 DeepSeek 页面（每百万 token）：高峰 `input $0.30`、`input_cached_tokens $0.006`、`output $1.20`；低峰为半价。Kimi K3.1 Pro 当前为 `input $2`、`output $10`。
  - 模型特定价期规则在 `data/fake/pricing_periods.json`，当前覆盖 2026 年中国法定节假日；应用仅接收通用规则，不硬编码 provider/model 名称。

## 4. 运行与自审

配置好 `.env` 后，执行：

```powershell
$env:PYTHONPATH = "src"
python scripts/live_higress_smoke.py
```

然后从 Langfuse 查询刚生成的 trace，检查：

- 模型名与 token 是否进入 generation；
- 是否有 input/output 和 reasoning；
- 根 trace、工具、检索、网关、策略 span 的层级与类型；
- 成本是否由 Langfuse model pricing 计算（`deepseek-flash` 应有高峰/Offpeak tier 和缓存 usage；`kimi-k3.1-pro` 应有标准 input/output 价格）；
- generation metadata 是否带 `pricing_period`，`usage_details` 是否包含 `input_cached_tokens`。

## 5. 自审记录（2026-12-21）

已使用本地 `.env` 中的 Langfuse 凭证完成一次真实采购分析，并通过 Langfuse Cloud 的 v2 observations API 读取 trace 树（Cloud 的旧 `/api/public/traces` 已于 2026-11-16 移除，改用 `GET /api/public/v2/observations`）。

- Trace：`https://cloud.langfuse.com/project/cmxwum9ly01toad0i83s2e19c/traces/f9aee49c5b65de2d8427b8da6b7b726a`
- 根 observation：`procurement_analysis`，类型 `AGENT`，session 与 trace name 已传播，environment 为 `development`
- 模型 observation：`model.call`，类型 `GENERATION`，model 为 `deepseek-flash`；模型时延约 5.8 秒，根 trace 约 5.84 秒
- Token：`input` 210（缓存未命中） + `input_cached_tokens` 1024（缓存命中） + `output` 1072；total 2306
- 价期 metadata：`pricing_period=offpeak`
- 成本：`costDetails` 合计 `$0.000677772`，由 Langfuse 模型定义推断
- 推理内容：generation output 中存在 `reasoning_content`
- 工具/检索：`tool.inventory`、`tool.contract`、`tool.budget` 为 `TOOL`，`evidence.search` 为 `RETRIEVER`，均有 input/output
- 层级：根 agent → gather_context/retrieve_evidence/generate_suggestion → tool/model/gateway/evidence；所有 observation 均带 session/trace name

本次自审发现并修复了：

1. trace-level 的 session/trace name 最初只出现在根 span，未传播到子 span；增加 OTel baggage + `BaggageSpanProcessor` 后，所有 observation 都带上这些字段。
2. 初版没有 Langfuse 模型价格，应用曾写入 `langfuse.observation.cost_details` 作为可复现替代；随后在 Langfuse 配置组织级模型价格，并按 [ADR 0006](adr/0006-langfuse-model-pricing.md) 改为 Langfuse 推断成本，同时上报缓存 usage 和 `pricing_period` metadata。
3. tool/retriever span 最初缺少 input/output；已补齐。
4. 增加 `langfuse.environment`，避免本地 trace 污染生产视图。

已知限制/假设：

- DeepSeek Flash 成本依靠 Langfuse 组织和项目模型定义；当前 `pricing_periods.json` 覆盖 2026 年中国法定节假日，跨年需要更新维护。
- Kimi K3.1 Pro 目前只有标准 input/output 定价；缓存写入/命中的细分计价尚未映射。
- 当前 Langfuse API key 仍没有 `models:CUD` 权限，模型定义通过 UI 或具备权限的 key 维护。
- 未命中缓存/命中缓存的 usage 依赖上游响应中的 `prompt_cache_hit_tokens`/`prompt_cache_miss_tokens`；如果网关或上游不返回这些字段，只有 `input` 会进入 Langfuse，成本会按普通输入计算。
- 默认 `OTEL_CAPTURE_CONTENT=true` 只适合 fake 数据；接入真实采购数据前应设为 `false` 或实现脱敏。
