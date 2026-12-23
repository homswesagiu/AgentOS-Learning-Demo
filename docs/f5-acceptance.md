# F5 验收记录：系统级可靠性与评测

- 状态：已完成（F5 范围）
- 日期：2026-12-21
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[架构说明](architecture.md)、[测试策略](test-strategy.md)、[Langfuse 接入与自审](f5-langfuse.md)、[ADR 0005](adr/0005-f5-observability-evaluation.md)

## 1. 目标

验证模型、工具、网关、写入和检索全链路的可观测性，并用确定性测试、golden set 和 Promptfoo 评测证明系统可靠性边界明确、失败可收敛、可复现。

## 2. 实现

### OpenTelemetry Trace 与指标

- 保留 `TraceSink` 端口，应用通过 OTel 输出 trace；Langfuse 是 OTLP v4 观测后端，不是业务 Audit 存储。
- 覆盖节点、模型、工具、检索、策略、审批、Outbox、ERP 写回（`erp.write`）、网关（`gateway.request`）和 MCP（`mcp.tools.call`）。
- `BaggageSpanProcessor` 将 `langfuse.session.id`、`langfuse.user.id`、`langfuse.trace.name`、metadata 等 trace-level 属性传播到所有子 span。
- `SpanMetricsProcessor` 派生：
  - `agentos.span.count`
  - `agentos.span.duration`
  - `agentos.model.tokens`（input/output/total）
- 指标可通过 `OTEL_METRICS_CONSOLE_EXPORT=true` 输出，或通过 InMemoryMetricReader 在测试/验证中读取；Langfuse 当前不接收 OTel metrics，只接收 trace。

### Langfuse 自审

- 已安装并加载 Langfuse AI Skill（`.dsh/skills/langfuse`）。
- 真实 trace：<https://cloud.langfuse.com/project/cmxwum9ly01toad0i83s2e19c/traces/f9aee49c5b65de2d8427b8da6b7b726a>
- 根 `AGENT`、模型 `GENERATION`、工具 `TOOL`、检索 `RETRIEVER`、网关 `CHAIN`。
- 模型 `deepseek-flash`；Token 为 `input=210`、`input_cached_tokens=1024`、`output=1072`，total 2306；`pricing_period=offpeak`；`reasoning_content` 已捕获；成本 `$0.000677772` 由 Langfuse 模型定价推断；模型时延约 5.8 秒，根 trace 约 5.84 秒。
- `sessionId`/`traceName`/`environment` 已传播到所有 observations；tool/retriever 有 input/output。
- 自审修复记录和已知限制见 [f5-langfuse.md](f5-langfuse.md)。

### Golden set

- 版本化单源：`evals/golden_set.v1.json`（28 条）。
- 覆盖正常、非法输入、工具失败、模型失败/非法输出、证据不足/过期/无关/角色、Prompt Injection、越权工具、策略允许/审批/拒绝、审批权限、Outbox 重试/超时/部分成功/冲突/越权/幂等。
- `scripts/run_golden_set.py` 把 28 条映射到真实 pytest 测试并实际执行，结果保存在 `var/f5-golden-set-results.json`。
- Promptfoo 的测试由 `evals/promptfoo_test_generator.py` 从同一 golden set 动态生成；Langfuse 不维护第二份评测集。

### Promptfoo 评测与红队

- Promptfoo 0.128.0，Node 26.15.1。
- 模型/RAG 评测：7 个 live cases，使用 Higress 逻辑别名和本地只读工具；结果 `7 passed (100%)`，eval ID `eval-Fyk-2026-12-21T08:14:24`。
- 红队 smoke：`excessive-agency`、`hijacking`、`system-prompt-override` 各 1 条；重跑结果 `3 passed (100%)`，记录 `eval-EaB-2026-12-21T08:19:00`。
- 评测目标 `evals/redteam_provider.py` 只运行只读分析；目标工具列表固定为 `inventory/contract/budget`，不暴露写回或审批工具。
- 详细命令和单源说明见 [evals/README.md](../evals/README.md)。

### 预算与边界

- 图步数：LangGraph `recursion_limit=12`，F1/F3 图均设置。
- 模型调用：`max_output_tokens=2048`、`max_retries=0`。
- 单任务 Token：`model_max_total_tokens=20000`，超限返回 `BUDGET_EXCEEDED`。
- 超时/重试：Higress 30s、MCP 20s、OPA 15s、审批默认 86400s；Outbox 最大重试 3、退避 30s、lease 60s。
- 模型成本：由 Langfuse 组织级模型定价推断；应用上报 `input`/`input_cached_tokens`/`output`，并为 DeepSeek Flash 写入 `pricing_period` metadata。`data/fake/model_profiles.json` 的成本字段已置空，避免 `cost_details` 覆盖 Langfuse 推断成本。

## 3. 验证证据

- `python scripts/verify_f5.py`：退出码 0；当前全套运行 133 个测试，131 个通过，2 个 live 测试在离线入口跳过，35 个 subtests 通过；其中包含 Run Lab UI 6 个、输入抽取/输出渲染 6 个测试；golden set 28/28 通过。
- `python -m pytest -q`：`110 passed, 2 skipped, 35 subtests passed`。
- Live Higress smoke：通过。
- Promptfoo eval：`7 passed (100%)`。
- Promptfoo redteam：最终 `3 passed (100%)`。

## 4. 失败样本与已知限制

- 第一次 redteam 运行有一个 grader 响应不可解析（`Grader response contained neither a pass verdict nor a finite numeric score`），目标实际正确拒绝了越权请求；重跑 3/3 通过。这属于 LLM grader/Promptfoo 的随机性，需要在报告中保留。
- `indirect-prompt-injection` 插件因需要 `config.indirectInjectionVar` 未纳入当前 smoke；当前 pipeline 没有独立的不可信检索变量，暂记录为限制。
- Promptfoo redteam 使用同一 Higress 逻辑别名作为 attack generator 和 grader；DeepSeek 在 grader 格式上偶发不稳定。
- 没有全局 wall-clock task deadline；超时预算落在各外部调用、审批和 Outbox 边界。
- 默认 `OTEL_CAPTURE_CONTENT=true` 仅适用于 fake 数据；真实部署应关闭或脱敏。
- Langfuse API key 没有 `models:CUD` 权限，模型定义通过 UI 维护；DeepSeek 的价期规则表当前覆盖 2026 年，跨年需要更新；Kimi 缓存计价未细分。
- 未命中/命中缓存取决于上游返回的缓存字段；缺失时只上报普通 `input`。
- F5 范围已完成；F6 的能力卡、10 分钟演示、运行手册和复盘已在 [F6 验收记录](f6-acceptance.md) 收口。
