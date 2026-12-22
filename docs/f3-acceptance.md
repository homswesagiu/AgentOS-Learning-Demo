# F3 验收记录：受控变更单写入

- 状态：已完成
- 日期：2026-12-20
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[测试策略](test-strategy.md)、[架构说明](architecture.md)、[延期项](deferred.md)

## 1. 目标

在 F1/F2 只读分析之上增加一条受治理的写入路径：

- 变更必须经过契约校验、服务端角色权限和 OPA 策略；
- 超过阈值或需要人工判断的变更必须经经理审批；
- 审批状态可持久化并在重启后继续；
- 写回前先持久化 Outbox 意图；
- 重复提交、并发修改、超时和部分成功不能造成不可控副作用；
- 当前只连接 fake ERP，不连接真实 ERP。

## 2. 契约与身份

- `BusinessPatch`：目标采购申请、新数量、目标版本 `expected_version`、理由。
- `PurchaseRequestChange`：变更单身份、任务/建议关联、业务补丁、版本、状态、策略决定、审批记录、Outbox 关联和写入结果。
- 变更单 `version` 是记录修订号；目标采购申请的版本由 `BusinessPatch.expected_version` 表达，策略和 fake ERP 都会检查它。
- 幂等键来源是服务端确定的业务意图：分析任务、建议、目标采购申请、新数量、目标版本和调用者，经 SHA-256 后得到 idempotency key 与确定性 change_id；客户端和模型不提供该键。
- 角色从 `data/fake/users.json` 解析。`--actor` 是本地 Demo 的身份入口，不是生产认证；服务端不接受调用方直接传入权限角色。
- 审批要求 `procurement_manager`，并拒绝申请人与审批人为同一用户。

## 3. 策略与审批

OPA/Rego 策略位于 `policies/procurement_change.rego`，默认拒绝。当前规则包括：

- 服务端角色不在允许范围：拒绝；
- 重复提交（同一采购申请存在活跃变更）：拒绝；
- 合同物料不一致、合同非 active、合同已过期：拒绝；
- 采购申请物料不一致、非 open、目标版本不一致：拒绝；
- 请求金额超过剩余预算：拒绝；
- 请求金额超过审批阈值：返回 `need_approval`；
- 其他满足条件的变更：返回 `allow`。

审批通过 LangGraph `interrupt`/`Command(resume)` 实现：

- 审批通过：变更进入 `queued`，创建 Outbox；
- 审批拒绝：变更进入 `rejected`，不创建 Outbox；
- 超过截止时间：`expire-approvals` 进入 `timed_out`，不创建 Outbox；
- SQLite checkpointer 保存审批暂停点；测试覆盖重启后继续审批。

## 4. Outbox 与 fake ERP

- `allow` 或审批通过的变更与 Outbox 意图在同一 SQLite 事务中持久化；Outbox 初始状态为 `pending`。
- worker 通过 claim/lease 领取到期条目，记录 attempt；租约过期后可被重新领取。
- 写回时再次检查变更是否处于可写状态，且策略允许或审批已通过；异常 Outbox 不会调用 ERP。
- fake ERP 以 idempotency key 保存写结果；同一键再次调用返回已有结果，不重复改变采购申请。
- 成功：变更与 Outbox 进入 `succeeded`；
- 可重试失败：重试并指数退避；超过最大次数进入 `manual_review`；
- 版本冲突、超时、部分成功和永久失败：进入 `manual_review`，保留写入结果和外部引用，等待人工处理；
- 当前没有自动财务补偿，人工队列就是安全出口。

## 5. 验收场景与验证

离线验证入口：

```powershell
python scripts/verify_f3.py
```

2026-12-20 结果：

- 全套测试 68 个，67 个通过，1 个真实 Higress smoke 在离线入口按预期跳过；
- CLI 跑通：分析 → 提交变更 → 策略 `need_approval` → 经理审批 → 入 Outbox → fake ERP 写回成功；
- 重复提交、重复 Outbox 处理、ERP 幂等重放、审批超时、审批拒绝、策略拒绝、目标版本冲突、租约恢复、超时后人工处理和部分成功均有测试；
- 角色越权、职责分离、策略引擎失败和异常 Outbox 均不会产生 ERP 副作用。

测试文件：`tests/test_f3_changes.py`。

## 6. 已知限制

- `--actor` 仍是本地 Demo 身份，未接入真实 SSO/认证。
- Outbox worker 是显式一次性 `process-outbox` 命令/服务入口，不是常驻守护进程或调度平台。
- `manual_review` 目前没有自动补偿或人工重放 CLI；需要后续运维流程。
- 策略在提交时评估，审批期间合同/预算读模型不重新评估；目标采购申请版本会在写入前由 ERP 检查。后续可在审批/写入前增加策略重评估。
- 未连接真实 ERP；Higress MCP、模型 fallback 和系统级评测仍属于 F4/F5。
