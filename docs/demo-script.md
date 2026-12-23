# 10 分钟演示脚本

目标：用一条“采购异常 MOTOR-42”链路，展示从只读分析到受控写回、从 MCP 到 Langfuse/Promptfoo 的可验证闭环。默认用 FakeModel 保证现场稳定；真实模型链路另见 `scripts/live_higress_smoke.py`。

## 0:00–1:30 定位与架构

讲述：

- 这是一个单场景、可验证的 AgentOS Demo，不是生产系统。
- 主线：`ProcurementException → 工具/证据 → 结构化建议 → 受控变更单 → 审批 → Outbox → fake ERP`。
- 边界：模型只做建议；工具只读；写入必须经过策略、服务端角色、审批、幂等和 Outbox。
- Higress 承担模型路由/fallback 与 REST-to-MCP；provider key 只在 Higress。

展示文件：[架构说明](architecture.md)、[可靠性不变量](verification.md)。

## 1:30–3:30 F1/F2：只读分析与证据

```powershell
$env:PYTHONPATH = "src"
python -m agentos run --input data/fake/procurement_exception.json --backend fake --db-path var/demo.sqlite3
python -m agentos show --task-id <task_id> --db-path var/demo.sqlite3
```

讲述：

- `FakeModel` 只接受逻辑别名 `procurement-analysis`；模型输出先经过 `SuggestionDraft`/`PurchaseSuggestion` 校验。
- 库存、合同、预算来自工具；证据来自 Chroma 检索，按角色、日期、当前版本和相似度过滤。
- 模型不能引用不存在的 `evidence_id`；没有证据时在调用模型前拒答。
- 展示 `show` 返回的 `evidence_ids`、`evidence`、`trace_id` 和 Audit 事件。

证据：`tests/test_f1_analysis.py`、`tests/test_f2_evidence.py`；golden `AN-*`、`EV-*`。

## 3:30–5:30 F3：受控写入

把 `<task_id>` 换成上一段返回的任务 ID：

```powershell
python -m agentos submit-change --task-id <task_id> --purchase-request-id PR-MOTOR42-001 --new-quantity 100 --expected-version 1 --reason "核对合同价后调整采购数量" --actor u-zhang --db-path var/demo.sqlite3
python -m agentos approve-change --change-id <change_id> --actor u-li --reason "合同和预算已核对" --db-path var/demo.sqlite3
python -m agentos process-outbox --db-path var/demo.sqlite3
python -m agentos show-change --change-id <change_id> --db-path var/demo.sqlite3
```

讲述：

- 金额超过阈值时停在 `pending_approval`，没有 Outbox；审批后才入队。
- 角色来自服务端 `users.json`；申请人与审批人必须是不同用户。
- Outbox 有幂等键、claim/lease、重试、超时/部分成功/冲突的人工处理路径。
- 模型和 MCP 没有写回工具。

证据：`tests/test_f3_changes.py`；golden `POL-*`、`WF-*`、`OUT-*`。

## 5:30–7:00 F4：MCP 与 fallback

```powershell
# 可选：运行前启动 FastAPI
python -m agentos serve-tools --host 0.0.0.0 --port 9000 --public-base-url http://host.docker.internal:9000

python -m agentos run --input data/fake/procurement_exception.json --backend fake --tool-backend mcp --db-path var/demo-mcp.sqlite3
python scripts/verify_f4.py
```

讲述：

- FastAPI 只暴露 inventory/contract/budget；Higress 通过 `mcp-server` 2.0.3 转成 MCP SSE `/agentos-tools/sse`。
- 应用侧 `McpProcurementToolGateway` 与本地适配器行为一致；MCP 错误显式失败。
- main/fallback = `deepseek-flash` / `kimi-k3.1-pro`；ModelProfile 要求结构化输出、上下文窗口和 fallback 约束。
- MCP 不暴露写回/审批工具，避免绕过 F3 治理。

证据：[F4 验收记录](acceptance.md)、[deploy/higress](../deploy/higress/README.md)、`tests/test_live_mcp.py`。

## 7:00–9:00 F5：可观测性与评测

展示：

- Langfuse trace（11 observations、generation、token、成本、时延、reasoning、缓存 usage 和价期 metadata）：[示例 trace](https://cloud.langfuse.com/project/cmxwum9ly01toad0i83s2e19c/traces/f9aee49c5b65de2d8427b8da6b7b726a)
- 离线验证结果：`python scripts/verify_f5.py`
- Promptfoo 结果：`.\\evals\\node_modules\\.bin\\promptfoo.cmd eval ...` 7/7；红队 3/3；golden set 28/28。

讲述：

- Trace 和 Audit 分离；Langfuse 只做观测。
- 预算：`graph_max_steps`、模型 output/total token、重试/超时、Outbox 次数。
- Golden set 是单一版本化来源，Promptfoo 与 pytest 共用。
- Langfuse 成本由模型定价推断：DeepSeek Flash 使用高峰/Offpeak tier 和缓存命中/未命中 usage；`pricing_period` 由应用按数据规则写入。
- 已知限制：Promptfoo grader 随机性、`indirect-prompt-injection` 未纳入、DeepSeek 价期表当前覆盖 2026 年、Langfuse key 无 `models:CUD`。

证据：[F5 验收记录](acceptance.md)、[Langfuse 自审](acceptance.md)、[evals README](../evals/README.md)。

## 9:00–10:00 复盘与边界

- 设计来自书本原则：契约先行、状态图/人工中断、默认拒绝、幂等 Outbox、证据引用、可观测性与评测分离。
- 做了哪些简化：fake ERP/数据、本地 Chroma 哈希向量、本地角色入口、单场景、无多租户/HA、MCP 只读、无自动补偿。
- 留作后续：真实 SSO（D-003）、常驻 Outbox worker（D-004）、审批后策略重评（D-005）、MCP 写工具（D-006）、间接 Prompt Injection（D-007）、LlamaIndex（D-002）。
- 交付入口：[README](../README.md)、[运行手册](runbook.md)、[能力卡](architecture.md)、[项目复盘](history.md)。

## 现场排障

- 端口/路由/temperature/fallback/Kimi 模型 ID 问题见 [运行手册的故障排查](runbook.md#5-故障排查)。
- 不要把 `.env`、provider token 或包含原始 token 的 Higress 日志投到屏幕。