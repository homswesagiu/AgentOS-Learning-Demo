# 测试策略

## 1. 基本原则

- **默认离线**：单元测试、契约测试和集成测试默认不访问网络，不依赖真实模型或真实外部系统。
- **Fake 先行**：模型、工具、证据、策略在测试中使用 Fake/替身；真实模型只做显式 smoke test 或评测。
- **证据驱动**：每个切片至少提供一个可重复执行的验证入口，并保留命令输出、测试报告、Trace/Audit、契约 Schema 或检查清单。
- **不验证“感觉”**：测试关注结构、状态、策略、副作用和证据，不比较模型逐字输出。
- **不泄漏秘密**：测试、日志和夹具中不出现 API Key、网关凭证或其他敏感信息。

## 2. 测试层级

| 层级 | 验证内容 | 工具/方式 | 开始时间 |
|---|---|---|---|
| 文档与设计检查 | 架构、不变量、ADR、端口、失败模型是否自洽 | 人工检查清单、代码评审 | B0 |
| 单元测试 | 契约校验、状态迁移、策略函数、幂等键规则 | pytest / unittest 兼容 | F1 起 |
| 契约测试 | Pydantic 输入输出、工具 Schema、错误分类 | pytest / unittest 兼容 + Fake 适配器 | F1 起 |
| 集成测试 | LangGraph + SQLite + 本地工具 + FakeModel 的纵向流程 | pytest / unittest、CLI smoke | F1 起 |
| 网关集成测试 | Higress 模型调用、OpenAPI → MCP、fallback、网关错误 | 真实 Higress + 本地服务 | F4 |
| 故障注入 | 重复提交、超时、崩溃、部分成功、权限拒绝、网关故障 | pytest / unittest + fake 外部系统 | F3–F5 |
| 评测与红队 | Prompt/模型/RAG 质量、Prompt Injection、工具越权 | Promptfoo、Langfuse | F5 |

模型相关测试分两层执行：

1. **默认测试**：使用 FakeModel，断言结构化输出、状态和错误路径，必须可离线重复运行；
2. **真实 smoke/eval**：显式配置 Higress 和 DeepSeek Key 后运行，用于验证真实链路和模型行为，不作为普通单元测试。

## 3. F1 测试入口

`pytest 9.2.0` 已安装到当前 Python 用户环境；测试文件基于标准库 `unittest` 编写，因此 `pytest` 和 `unittest` 均可运行。推荐命令为 `python -m pytest -q`。

当前固定入口：

```powershell
python scripts/verify_f1.py
```

该脚本运行 F1 离线测试、CLI 只读分析与任务状态读取。手动入口：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -t . -v
python -m agentos run --input data/fake/procurement_exception.json --backend fake --db-path var/f1-smoke.sqlite3
```

真实 Higress smoke 使用独立入口，未设置 `RUN_LIVE_HIGRESS=1`、`MODEL_BACKEND=higress`、`HIGRESS_BASE_URL`、`HIGRESS_API_KEY` 时会明确跳过：

```powershell
python scripts/live_higress_smoke.py
```

F1 的真实 smoke 已于 2026-12-20 通过。

## 4. F1 最小验收场景

| 场景 | 预期 |
|---|---|
| 正常异常单 + FakeModel | 返回合法 `PurchaseSuggestion`、trace_id，并有 Audit 记录 |
| 非法输入（缺字段、负数量、非法金额） | 被 Pydantic/业务校验拒绝，返回明确错误，不进入模型调用 |
| 工具失败或数据缺失 | 明确失败或返回“数据不足”，不编造 |
| 模型返回非法 JSON/缺字段/类型错误 | 结构化校验拒绝；不产生业务动作，记录失败 Trace |
| 任务重启 | SQLite 任务状态可读取，任务状态不丢失 |
| 没有写回工具 | 检查工具注册表，确认 F1 无写入能力 |
| 真实 Higress smoke | 设置 `RUN_LIVE_HIGRESS=1` 后应用用逻辑别名调用成功；应用代码和领域对象中无 provider Key、无硬编码模型 ID |

## 5. F2 测试入口与验收场景

F2 当前入口：

```powershell
python scripts/verify_f2.py
```

它运行包含 F1/F2 的离线测试、CLI 证据化只读分析和任务状态读取。F2 阶段全套测试为 31 个：30 个离线测试通过，1 个真实 Higress smoke 在离线入口跳过。

| 场景 | 预期 |
|---|---|
| 正常分析 | 建议包含可解析的 `EvidenceRef`，source/version/snippet/locator 非空 |
| 过期版本 | 过期 v1 不进入当前证据，使用当前 v2 |
| 角色权限 | 普通用户看不到经理专属文档；经理角色可检索 |
| 无证据 | guest 角色获得空证据，在模型调用前返回 `EVIDENCE_NOT_FOUND` |
| 无关查询 | 相似度阈值拒绝，返回空证据 |
| 无证据引用 | 模型 `evidence_ids` 为空时失败 |
| 未知证据引用 | 模型引用未检索到的 `evidence_id` 时失败 |
| 真实 Higress smoke | 真实模型返回带证据引用的建议，测试通过 |

## 6. F3 测试入口与验收场景

F3 当前入口：

```powershell
python scripts/verify_f3.py
```

它运行 F1/F2/F3 离线测试，并通过 CLI 执行“分析 → 提交变更 → 经理审批 → Outbox → fake ERP”。F3 阶段全套测试为 68 个：67 个离线测试通过，1 个真实 Higress smoke 在离线入口跳过。F3 测试同时调用真实的本地 OPA 和 fake ERP 适配器，不使用策略 Fake。

| 场景 | 预期 |
|---|---|
| 金额低于阈值 | 策略 `allow`，直接入 Outbox，不触发审批 |
| 金额高于阈值 | 策略 `need_approval`，停在待审批状态，不创建 Outbox |
| 预算/合同/版本/角色冲突 | 策略 `deny`，记录理由，外部副作用为 0 |
| 重复提交 | 相同幂等键返回已有变更单，只产生一次副作用 |
| 活跃重复变更 | OPA 拒绝同一采购申请的第二条活跃变更 |
| 越权与职责分离 | 非经理不能审批；申请人不能审批自己的变更 |
| 审批通过/拒绝/超时 | 通过创建 Outbox；拒绝和超时不创建 Outbox |
| 审批重启 | SQLite checkpointer 恢复暂停点，重启后可审批 |
| 重试与退避 | 可重试失败回到 pending，按退避重试，成功后只写一次 |
| 并发/超时/部分成功 | 版本冲突、超时、部分成功进入 `manual_review` |
| 崩溃恢复 | 过期 lease 可重新 claim；ERP 幂等键避免二次写 |
| 异常 Outbox | 未通过策略/审批的 Outbox 不能调用 ERP |

## 7. F4 测试入口与验收场景

F4 当前入口：

```powershell
python scripts/verify_f4.py
```

它自动启动 FastAPI 工具服务（如果尚未运行），运行 F1–F4 离线/集成测试，并通过 Higress 验证 MCP `tools/list` 和 `tools/call`。F4 阶段全套测试为 89 个：87 个离线/集成测试通过，2 个 live 测试在离线入口跳过。

额外的现场验证：

```powershell
$env:RUN_LIVE_MCP = "1"
python -m pytest -q tests/test_live_mcp.py
python scripts/live_higress_smoke.py

# 会临时使主模型失败并重启 Higress；脚本在 finally 中恢复配置，必须显式确认。
python scripts/verify_f4_failover.py --confirm
```

| 场景 | 预期 |
|---|---|
| OpenAPI 兼容性 | FastAPI 导出 OpenAPI 3.0.3，Higress 转换器可解析 |
| 工具白名单 | OpenAPI 和 MCP 只暴露 inventory/contract/budget |
| MCP tools/list | 经 Higress 返回三个只读工具 |
| MCP tools/call | 返回结果与本地 JSON 适配器一致 |
| MCP 错误 | 无法连接、无效 JSON、schema 不匹配显式失败 |
| ModelProfile | 主/备模型能力、fallback 约束不满足时拒绝启动或拒绝响应 |
| fallback | 主模型失败时 Higress 切换到 `kimi-k3.1-pro`；恢复后回到 `deepseek-flash` |
| 请求关联 | 应用 trace/task ID 出现在 Higress access log |
| 写回边界 | MCP 不提供写回/审批工具，F3 治理路径不被绕过 |

F4 的 MCP live 测试和真实 Higress smoke 默认跳过；离线入口不会伪装成功。

## 8. F5 测试入口与验收场景

F5 当前入口：

```powershell
python scripts/verify_f5.py
```

它运行当前全套离线/集成测试（133 个测试，131 个通过，2 个 live 测试在离线入口跳过；其中 Run Lab UI 6 个、输入抽取/输出渲染 6 个）及 28 条 golden set；结果报告写入 `var/f5-golden-set-results.json`。

现场验证：

```powershell
cd evals
.\node_modules\.bin\promptfoo.cmd eval -c promptfoo.config.yaml --no-cache --no-share -o ..\var\promptfoo-results.json
$env:CI = "1"
.\node_modules\.bin\promptfoo.cmd redteam run -c redteam.config.yaml --no-cache --force -o redteam.generated.yaml
cd ..
python scripts/live_higress_smoke.py
```

| 场景 | 预期 |
|---|---|
| OTel trace | 根 agent、模型 generation、工具、检索、策略、审批、Outbox、网关、MCP 可观察 |
| Langfuse 自审 | trace/token/cost/latency/input-output/reasoning 可见；session/environment 传播 |
| Langfuse 模型定价 | generation 用 `input`/`input_cached_tokens`/`output`，价期 metadata 选择高峰/低峰 tier；`costDetails` 由 Langfuse 推断 |
| Golden set | 28 条覆盖正常、拒绝、超时、冲突、证据、越权、Prompt Injection |
| Promptfoo eval | 7 个 live cases 全部通过 |
| Promptfoo redteam | 3 个插件 smoke 通过；保留 grader 随机性和 `indirect-prompt-injection` 未配置的限制 |
| 预算 | 图步数、模型 token/output/retry、超时和 Outbox 重试有边界并测试 |
| 单一来源 | pytest 与 Promptfoo 都从 `evals/golden_set.v1.json` 读取 |

## 9. 每个切片的完成证据

- 可重复运行的测试/脚本入口；
- 测试通过记录或检查清单；
- 适用不变量的测试映射；
- 真实外部依赖的 smoke/eval 结果（如果该切片要求）；
- 失败路径和已知限制。

没有证据或证据无法复现的切片，不进入下一片。发布门槛见学习计划第 7 节。
