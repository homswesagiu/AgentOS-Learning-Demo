# 延期项

只允许延期能力深度，不允许延期结构正确性和写入治理项。

| 编号 | 延期内容 | 影响 | 触发条件 | 计划处理切片 | 状态 |
|---|---|---|---|---|---|
| D-001 | ModelProfile 运行时能力校验（结构化输出、上下文和 fallback 约束） | F1 仅使用逻辑别名，尚未在运行时强制校验模型能力；F1 没有 fallback | F4 开始配置 fallback 或增加新模型前 | F4 | Closed（F4 已完成主/备配置校验和实际模型校验） |
| D-002 | LlamaIndex 检索适配器 | 当前 F2 使用 Chroma + 本地确定性哈希向量，检索质量是词法基线；LlamaIndex 因当前环境不可安装尚未接入 | 环境可安装 LlamaIndex，或检索质量不足以支撑场景时 | F6 后的检索增强 | Open |
| D-003 | 真实认证/SSO 与 actor 身份绑定 | F3 的 `--actor` 是本地 Demo 身份入口；角色由服务端解析，但身份本身未认证 | 进入真实部署或对外 API 前 | F6 后的生产化 | Open |
| D-004 | 常驻 Outbox worker、调度和 manual_review 人工重放/自动补偿 | F3 worker 是显式一次性 `process-outbox`；异常进入 `manual_review`，无自动补偿或运维重放命令 | 需要持续后台写回或运维人工队列时 | F6 后的生产化 | Open |
| D-005 | 审批后重评合同/预算策略 | F3 在提交时评估策略，审批期间合同/预算变化不会重评；目标采购申请版本仍由 ERP 检查 | 合同/预算可能在审批期间变化，或接入真实系统前 | F6 后的生产化 | Open |
| D-006 | 通过 MCP 暴露受治理的写回/审批工具 | 当前 MCP 只暴露只读 inventory/contract/budget；F3 写入仍走应用侧 ChangeService、审批和 Outbox，无法由外部 MCP agent 发起写回 | 需要外部 Agent 经 MCP 提交变更并走审批时 | F6 后的扩展 | Open |
| D-007 | Promptfoo `indirect-prompt-injection` 红队插件覆盖 | 当前该插件因缺少 `config.indirectInjectionVar` 被跳过；直接 Prompt Injection、hijacking、excessive-agency 和 system-prompt-override 已覆盖，但 RAG/外部变量间接注入没有自动 smoke | 引入外部检索内容、第三方工具结果或其他不可信变量时，或正式发布前 | F6 后的评测增强 | Open |

## 记录规则

新增延期项时必须写明：

- 延期的具体能力；
- 对可靠性、安全性或评测的影响；
- 重新处理的触发条件；
- 计划在哪个切片补齐。

涉及模型不能直接写入、权限/策略、幂等、Outbox、恢复、Audit、Trace 和证据可追溯的项不得延期。

F6 已复查：D-001 已关闭；其余项均保留明确触发条件。选做的设备维修工单第二场景和 Temporal 评估不属于必须交付，本轮未实施。
