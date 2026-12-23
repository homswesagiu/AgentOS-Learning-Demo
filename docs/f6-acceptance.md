# F6 验收记录：平台化收口与复用验证

- 状态：核心 F6 已完成；选做设备维修工单场景未实施
- 日期：2026-12-21
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[README](../README.md)、[能力卡](capability-cards.md)、[运行手册](runbook.md)、[项目复盘](retrospective.md)、[演示脚本](demo-script.md)

## 1. 交付清单

- [x] 主 Agent、只读工具、证据检索、策略、变更工作流、MCP Gateway、Model Gateway 的能力卡：[capability-cards.md](capability-cards.md)
- [x] README 收口：运行方式、架构入口、示例命令、测试/评测结果、mock 清单、未实现清单
- [x] 业务链路说明：从角色、动作、MOTOR-42 数据、代码入口和阅读顺序解释业务：[business-flow.md](business-flow.md)
- [x] 类与接口参考：列出业务类、端口、服务、适配器、错误类、字段、方法、字段作用和端口实现映射：[class-and-interface-reference.md](class-and-interface-reference.md)
- [x] 业务调用链路图：按文件/函数、参数、返回和副作用展示分析、变更、MCP、观测旁路：[call-chain-diagram.md](call-chain-diagram.md)
- [x] Run Lab UI 扩展：只读分析页面、默认示例、8 步时间线和运行事件收集：[ui-run-lab.md](ui-run-lab.md)
- [x] ADR 汇编：[decisions.md](decisions.md)（ADR 0001–0005）
- [x] 故障注入记录：[fault-injection.md](fault-injection.md)
- [x] 运行手册：[runbook.md](runbook.md)（含 Higress、Redis、FastAPI、模型路由、MCP、Langfuse、Promptfoo 和故障排查）
- [x] 10 分钟演示脚本：[demo-script.md](demo-script.md)
- [x] 一页项目复盘：[retrospective.md](retrospective.md)
- [x] 复查 [deferred.md](deferred.md)：D-001 已关闭；D-002 至 D-007 保留明确触发条件和后续切片
- [ ] 选做“设备维修工单”轻量场景：本轮未实施；原因是 F6 以交接和证据收口为主，第二场景不是本项目的最小闭环必需项
- [ ] 选做 Temporal 评估：本轮未实施；当前任务时长和跨进程调度需求不明确，保留为 future experiment

## 2. 最终验证

- `python scripts/verify_f5.py`：当前全套 133 个测试，131 个通过，2 个 live 测试在离线入口跳过，35 个 subtests 通过；其中 Run Lab UI 6 个、输入抽取/输出渲染 6 个；golden set 28/28。
- `python -m pytest -q`：`110 passed, 2 skipped, 35 subtests passed`。
- 真实 Higress smoke、F4 fallback 复核和 MCP live 测试均在对应阶段通过；F6 未改变业务代码。
- Promptfoo 模型/RAG 评测 7/7；红队 3/3（一次 grader 解析波动后重跑）。
- Langfuse trace 自审：[示例 trace](https://cloud.langfuse.com/project/cmxwum9ly01toad0i83s2e19c/traces/f9aee49c5b65de2d8427b8da6b7b726a)；DeepSeek Flash 使用 Langfuse 模型定价、缓存 usage 和 `pricing_period=offpeak`。

## 3. 发布门槛对照

| 门槛 | 结果 | 说明 |
|---|---|---|
| 模型输出结构化校验 | 通过 | `SuggestionDraft`/`PurchaseSuggestion`；非法输出测试 |
| 成功、审批、拒绝、证据不足、失败路径 | 通过 | LangGraph 分析图 + 审批图 |
| 审批中断后重启恢复 | 通过 | SQLite checkpointer；F3 测试 |
| 工具结构化错误/审计 | 通过（Demo 范围） | 工具只读；Audit 统一记录；本地无登录鉴权仍是限制 |
| 写回幂等/并发/超时 | 通过 | 幂等键、Outbox、fake ERP 故障注入 |
| 策略拦截与写入为 0 | 通过 | OPA 默认拒绝；F3/golden set |
| 证据引用可解析 | 通过 | 证据解析与引用拒绝测试 |
| Trace/Audit 分离 | 通过 | SQLite Audit + OTel/Langfuse trace |
| 评测覆盖与记录 | 通过 | 28 条 golden set、Promptfoo eval/redteam |
| 能力卡 | 通过 | `docs/capability-cards.md` |
| README 已实现/简化/未实现 | 通过 | README 与 deferred/failures 链接 |
| 最大步数/重试/Token/超时预算 | 通过（Demo 范围） | 图步数、模型 token/retry、外部调用/审批/Outbox；无全局 wall-clock deadline |

## 4. 已知限制

- 真实认证/SSO、MCP 写工具、常驻 Outbox worker、自动补偿、审批后策略重评、`indirect-prompt-injection`、LlamaIndex 仍未完成，均已在 deferred 中列明触发条件。
- FastAPI/MCP 只读路径是本地无登录 Demo；Higress 的凭证管理不替代应用侧的授权。
- 成本由 Langfuse 模型定价推断；DeepSeek 的价期规则表当前覆盖 2026 年，Kimi 缓存计价未细分。
- Promptfoo 红队由 LLM 生成和评分，可能波动；本次保留第一次 grader 解析失败并记录重跑结果。
- 选做的第二场景和 Temporal 评估没有实施，因此“平台复用验证”evidence 限于端口/适配器、能力卡和运行手册，不是第二个业务 Demo。
