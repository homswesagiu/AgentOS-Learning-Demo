# ADR 0006：由 Langfuse 模型定价计算成本

- 状态：Accepted
- 日期：2026-12-21
- 关联：[ADR 0005](0005-f5-observability-evaluation.md)、[F5 验收记录](../acceptance.md)、[Langfuse 接入与自审](../acceptance.md)

## 背景

F5 首次接入时，Langfuse API key 缺少 `models:CUD` 权限，因此用应用侧 `ModelProfile` 费率写入 `langfuse.observation.cost_details`。现在 Langfuse 项目已配置组织级模型价格：

- 默认 tier：`input`、`input_cached_tokens`、`output` 使用标准（高峰）价格；
- `Offpeak` tier：通过 generation metadata `pricing_period=offpeak` 选择低峰价格；
- 模型定义使用精确 usage key，且 scope 为 `ORGANIZATION`。

应用侧 `cost_details` 会覆盖 Langfuse 推断成本，因此需要切换成本来源。

## 决策

1. **Langfuse 模型定义为模型成本的 source of truth**；应用不再对 live 请求发送 `cost_details`。
2. `data/fake/model_profiles.json` 保留 schema 中的可选成本字段，但 live 数据将其置为 `null`，避免覆盖 Langfuse 推断价格。
3. 应用上报互斥的 usage bucket：
   - `input` = 未命中缓存的输入 token；
   - `input_cached_tokens` = 命中缓存的输入 token；
   - `output` = 输出 token；
   - `total` = DeepSeek 返回的总 token。
4. 应用通过 `langfuse.observation.metadata.pricing_period` 写入 `peak` 或 `offpeak`，由数据文件 `data/fake/pricing_periods.json` 中的模型规则计算。计算时间为请求发起时的 UTC 时间；周一至周五的高峰窗口和 2026 年中国法定节假日按官方规则维护。
5. 模型特定价格规则不写进 `src/agentos` 业务代码；应用只接收通用 `pricing_rules`，以满足 provider-neutral 边界测试。

## 后果

- 新 trace 的 `costDetails` 由 Langfuse 模型定义计算。2026-12-21 的 live trace `f9aee49c5b65de2d8427b8da6b7b726a` 显示：
  - `input=210`、`input_cached_tokens=1024`、`output=1072`；
  - `pricing_period=offpeak`；
  - 成本 `$0.000677772`。
- 成本依赖 Langfuse 模型定义与权限；导入历史 trace 时，旧 trace 不会重算成本。
- `pricing_periods.json` 的节假日表需要按年更新；当前覆盖 2026 年，其他年份按工作日时间窗计算但缺少节假日例外。
- 应用侧的旧 `model_costs` 参数仍可用于测试或显式回退，但 live 配置不使用。