# ADR 0003：F3 受控写入治理

- 状态：Accepted
- 日期：2026-12-20
- 相关：[F3 验收记录](../acceptance.md)、[架构说明](../architecture.md)、[学习计划](../../AgentOS-Demo-学习计划.md)

## 背景

F3 首次允许系统写回业务系统。写入必须同时具备策略、服务端权限、人工审批、幂等、Outbox 和恢复能力，不能先开放写入再补治理。当前目标是学习型 Demo，不连接真实 ERP。

## 决策

1. **分析与写回分离**：F1/F2 的只读分析图不直接调用 ERP。F3 增加独立的 `ChangeService` 和变更审批图，输入是已完成的采购建议和 `BusinessPatch`。
2. **策略默认拒绝**：使用本地 OPA CLI 执行 `policies/procurement_change.rego`；金额阈值、预算、合同、版本、重复提交和角色规则都返回结构化理由。OPA 不可用或无法解析时按失败关闭，不写回。
3. **服务端角色**：`JSONUserDirectory` 从服务端文件解析 actor 的角色；客户端和模型不传入权限角色。`--actor` 只是本地 Demo 身份入口，真实认证延期到 F4。
4. **幂等键来源**：由服务端从任务、建议、目标采购申请、新数量、目标版本和调用者派生 SHA-256 幂等键与确定性 change_id。目标采购申请版本使用 `expected_version` 做乐观并发检查。
5. **审批使用 LangGraph interrupt/resume + SQLite checkpointer**：需要审批时暂停；通过、拒绝和超时都使用 resume；审批暂停点可跨进程恢复。审批要求经理角色，并拒绝申请人与审批人相同。
6. **Outbox 先于写回**：策略允许或审批通过后，变更单状态与 Outbox 意图在 SQLite 事务中持久化。worker 使用 claim/lease 和最多尝试次数；可重试失败按指数退避；冲突、超时、部分成功和重试耗尽进入 `manual_review`。
7. **写回前再次门禁**：worker 调用 ERP 前检查变更状态及策略/审批结果；异常 Outbox 不能绕过审批。FakeErpGateway 用 idempotency key 保存写结果，防止重复副作用。
8. **当前不实现自动补偿**：无法确认的超时、部分成功和冲突转入人工队列；一次性 `process-outbox` 命令是 worker 入口，不是常驻守护进程。

## 后果

- F3 的正常写回路径只有 `ChangeService` → OPA/审批 → Outbox → FakeErpGateway，模型没有写工具。
- 需要后续补齐真实认证、常驻 worker/调度、人工重放/自动补偿，以及审批后对合同/预算的策略重评。
- F1/F2 的只读分析保持原边界；F3 不改用真实 ERP，也不将 MCP 当作业务治理层。