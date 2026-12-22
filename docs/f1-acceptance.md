# F1 验收场景：只读采购异常分析

- 状态：F1 已完成；真实 Higress smoke 已通过
- 相关：学习计划 F1、[测试策略](test-strategy.md)、[架构说明](architecture.md)

## 1. 目标

输入一份采购异常单，查询 fake 的库存、合同、预算，经 Higress 调用模型别名 `procurement-analysis`，输出结构化的 `PurchaseSuggestion`，并留下 trace 和 Audit。

F1 不包含：RAG/EvidenceRef、MCP、写回、策略、审批、OPA、模型 fallback。

## 2. 最小 fake 数据

F1 在 `data/fake/` 创建了以下数据（字段语义如下，实际契约见 `src/agentos/domain/contracts.py`）：

| 数据 | 最小字段 |
|---|---|
| 采购异常 | 异常编号、物料号 `MOTOR-42`、异常类型、数量、申请人、发生时间、描述 |
| 库存 | 物料号、可用数量、安全库存、补货周期 |
| 合同 | 物料号、供应商、合同单价、合同有效期、状态 |
| 预算 | 采购类别、剩余预算、金额阈值 |

至少准备一个正常样例和一个触发异常的数据组合；数据全部为本地 fake 数据。

## 3. 模型调用

- 应用请求的模型别名：`procurement-analysis`。
- Higress 将别名映射到上游 DeepSeek 模型 `deepseek-flash`。
- provider API Key 只存在 Higress；应用侧只保存 `HIGRESS_BASE_URL` 和 `HIGRESS_API_KEY`。
- 应用侧 SDK 不出现 DeepSeek Key，也不直接请求 DeepSeek API。

## 4. 输出最小要求

`PurchaseSuggestion` 至少包含：

- 建议标识和对应异常编号；
- 物料号；
- 建议动作或建议内容；
- 建议理由（基于工具结果）；
- 数据质量提示或风险标记；
- 版本字段。

响应外层包含 `trace_id`。F1 的 schema 可以在实现时调整，但必须经 Pydantic 严格校验并导出 JSON Schema。

## 5. 验收场景

1. **正常场景**：样例异常单经 fake 工具和 FakeModel 返回合法建议；离线测试可重复通过。
2. **非法输入**：缺字段、非法金额或负数量被校验拒绝，不调用模型。
3. **工具失败/数据缺失**：明确失败或返回数据不足，不编造数据。
4. **非法模型输出**：非法 JSON、缺字段或类型错误被拒绝，记录失败 Trace，不产生业务动作。
5. **重启恢复**：任务状态可从 SQLite `TaskStore` 读取。
6. **真实模型 smoke**：配置 Higress 后，使用逻辑别名真实调用成功，应用代码无 provider Key、无硬编码模型 ID。
7. **无写入能力**：工具注册表中不存在写入工具，F1 没有写回路径。

## 6. 证据

- 离线 `unittest` / `pytest` 结果（`pytest 9.2.0` 已安装）；
- CLI smoke 输出与 trace_id；
- Higress 真实模型 smoke 结果（待配置后补充）；
- 对应的 Audit 记录；
- 检查“应用代码/领域对象无 provider Key、无硬编码模型 ID”的测试结果。

## 7. 当前验证记录

- 2026-12-20：`python scripts/verify_f1.py` 运行通过。离线测试 21 个通过；真实 Higress smoke 在未显式启用时按预期跳过。
- 2026-12-20：FakeModel CLI 输出 `status=completed`、合法 `PurchaseSuggestion` 和 trace_id；`show` 能读回已持久化任务。
- 2026-12-20：配置 Higress、DeepSeek provider、`procurement-analysis` 路由匹配和网关端口后，`python scripts/live_higress_smoke.py` 通过（`Ran 1 test ... OK`）。
