# 业务链路说明

这份文档从业务视角说明这个 Demo 到底做什么，以及对应的代码入口。它和 [架构说明](architecture.md) 的区别是：架构文档解释模块边界，这里解释用户、动作和业务结果。

代码注释约定：`src/agentos` 中每个模块、类和函数都使用中文 docstring；函数/类说明先写“它是什么/做什么”，必要细节再补充在下面。

类、接口和字段的逐项参考见 [class-and-interface-reference.md](class-and-interface-reference.md)；从函数到函数的完整调用链见 [call-chain-diagram.md](call-chain-diagram.md)；本地可视化过程页面见 [ui-run-lab.md](ui-run-lab.md)。

## 1. 一句话

这个 Demo 只做两条业务主线：

1. **采购异常分析**：读库存、合同、预算和制度证据，给出有依据的采购建议，不写业务系统。
2. **采购申请数量变更**：对已有采购申请提出数量变更，经过策略、角色、审批和 Outbox 后写回 fake ERP。

另外，分析链路前面可选增加自然语言输入抽取：AI 只把用户原话抽取为 `ProcurementExceptionDraft`，用户确认后再进入分析；这不属于新的业务写入能力。分析完成后也可由 AI 将结构化建议渲染为自然语言摘要，摘要不参与业务决策。

## 2. 只读分析链路

```text
采购异常 JSON
  → AnalysisService 创建任务
  → LangGraph 固定分析流程
      → 读取库存、合同、预算
      → 检索制度证据（角色/有效期/版本过滤）
      → 组装 Prompt 调模型
      → 校验结构化建议和证据引用
  → 返回 PurchaseSuggestion
  → 保存 Task/Audit 与 OTel trace
```

对应文件：

- 业务契约：[contracts.py](../src/agentos/domain/contracts.py)
- 主流程：[graph.py](../src/agentos/application/graph.py)
- 服务入口和任务持久化：[service.py](../src/agentos/application/service.py)
- 只读工具：[tools.py](../src/agentos/adapters/tools.py)
- 证据检索：[evidence.py](../src/agentos/adapters/evidence.py)
- 模型网关：[models.py](../src/agentos/adapters/models.py)

模型只生成 `SuggestionDraft`，应用验证后再补系统字段形成 `PurchaseSuggestion`。模型引用的 `evidence_id` 必须来自本次检索结果。

## 3. 受控变更链路

```text
提交数量变更
  → OPA 策略 + 服务端角色
  → allow / need_approval / deny
  → need_approval 时进入人工审批
  → Outbox 入队
  → fake ERP 写回
  → succeeded / manual_review / denied / rejected
```

业务规则在 [procurement_change.rego](../policies/procurement_change.rego)：金额阈值、预算、合同状态和有效期、采购申请状态和版本、重复提交、角色。模型和 MCP 没有写回/审批工具。

对应文件：

- 变更服务：[change_service.py](../src/agentos/application/change_service.py)
- 审批状态图：[change_graph.py](../src/agentos/application/change_graph.py)
- 策略适配器：[opa.py](../src/agentos/adapters/opa.py)
- 服务端角色表：[users.py](../src/agentos/adapters/users.py)
- Task/Audit/Change/Outbox 持久化：[persistence.py](../src/agentos/adapters/persistence.py)
- fake ERP：[fake_erp.py](../src/agentos/adapters/fake_erp.py)
- CLI 入口：[cli.py](../src/agentos/cli.py)

## 4. MOTOR-42 示例

| 项目 | 值 |
|---|---:|
| 可用库存 | 40 |
| 安全库存 | 60 |
| 库存缺口 | 20 |
| 合同单价 | 1,280 CNY |
| 剩余预算 | 150,000 CNY |
| 审批阈值 | 100,000 CNY |
| 异常申请数量 | 120 |
| 当前采购申请数量 | 50 |

- `120 × 1,280 = 153,600`，超过剩余预算，策略会拒绝。
- `100 × 1,280 = 128,000`，在预算内但超过审批阈值，需要经理审批。
- 异常申请数量 120 与库存缺口 20 不匹配，模型会要求补充需求依据。

所以业务结果通常是：**先核对价格和需求，再调整数量；超阈值走审批，超预算直接拒绝。**

## 5. 角色

| 用户 | 角色 | 业务动作 |
|---|---|---|
| 张工 `u-zhang` | `procurement_user` | 发起分析、提交变更 |
| 李经理 `u-li` | `procurement_manager` | 审批/拒绝变更 |
| 陈经理 `u-chen` | `procurement_manager` | 审批/拒绝变更 |
| 访客 `u-guest` | 无角色 | 不能获取受限证据或提交变更 |

审批接口会拒绝申请人审批自己的变更。

## 6. 外部系统与 MCP 的位置

- 应用只向 Higress 发送逻辑别名 `procurement-analysis`；实际模型和 provider key 在 Higress。
- `FastAPI` 只暴露只读的库存/合同/预算端点：[tool_service.py](../src/agentos/api/tool_service.py)。
- Higress 把这些端点转成 MCP；应用通过 [mcp_tools.py](../src/agentos/adapters/mcp_tools.py) 调用。
- 本地工具和 MCP 工具语义一致；MCP 不暴露写回、审批或 Outbox。

## 7. 明确不在当前业务范围内

- 新建采购订单、付款、发票、对账
- 修改价格、供应商或合同
- 真实 ERP/合同/库存系统写入
- 自动补偿 `manual_review`
- 真实认证/SSO、多租户、生产部署
- 第二场景“设备维修工单”（F6 选做，未实施）

## 8. 建议阅读顺序

1. [contracts.py](../src/agentos/domain/contracts.py)：先看业务对象。
2. [graph.py](../src/agentos/application/graph.py)：看只读分析如何编排。
3. [change_service.py](../src/agentos/application/change_service.py)、[change_graph.py](../src/agentos/application/change_graph.py)：看变更、审批和 Outbox。
4. [procurement_change.rego](../policies/procurement_change.rego)：看策略规则。
5. [runtime.py](../src/agentos/runtime.py)：看这些对象如何装配运行。
6. [golden_set.v1.json](../evals/golden_set.v1.json) 和 [f3-acceptance.md](f3-acceptance.md)：看业务边界和验收证据。

可观测与评测相关的 `tracing.py`、`pricing.py`、`evals/` 不改变业务行为，解释的是“如何观察和验证”。
