# Run Lab UI（本地只读分析页面）

Run Lab 是一个本地只读 UI，用来观察采购异常分析的真实过程：输入什么、查了什么、发给模型什么、模型返回什么、哪一步失败。

它不是新的业务实现：页面只调用 `AnalysisService`，不重复实现策略、证据、工具或写入逻辑。

## 1. 启动

```powershell
$env:PYTHONPATH = "src"
python -m agentos serve-ui --host 127.0.0.1 --port 9100
```

打开 `http://127.0.0.1:9100/`。

- 默认绑定 `127.0.0.1`
- 默认使用 `.env` 中的模型、工具、数据库和 Langfuse 配置
- 页面上的“模型”选择可以临时选择 `FakeModel` 或 `Higress`
- `--db-path` 可以覆盖任务/审计数据库
- 原有的 `serve-tools` 保持不变，仍用于 Higress OpenAPI → MCP

## 2. 页面能力

### 输入区

- 自然语言输入框 + “AI 解析为结构化字段”按钮
- AI 解析需要选择 `Higress`；`FakeModel` 不解析自然语言
- 解析后填充结构化表单，并显示缺失字段和需要确认的问题
- 异常 ID、物料、异常类型、数量、申请人、时间、描述
- 角色，逗号分隔
- 模型：`FakeModel`、`Higress` 或跟随 `.env`
- “显示完整内容”开关
- “分析后用 AI 生成自然语言摘要”开关
- 默认示例来自 `evals/golden_set.v1.json`
- 默认自然语言文本会带上示例里的申请人、数量和发生时间；`exception_id` 由抽取服务生成
- `ProcurementException` 仍要求完整字段；`quantity`、`requested_by`、`occurred_at` 缺失时不会自动补值

### 两种使用方式

```text
方式一：自然语言 + Higress
自然语言输入
  -> AI 抽取 ProcurementExceptionDraft
  -> 填充并确认结构化表单
  -> 运行分析（真实模型）
  -> 可选 AI 自然语言摘要

方式二：结构化 + FakeModel
结构化表单
  -> 运行分析（FakeModel）
  -> 直接返回结构化结果
```

### 过程区

页面显示 8 个步骤：

1. 接收输入
2. 校验输入
3. 读取工具数据
4. 检索证据
5. 构建模型请求
6. 调用模型
7. 校验建议
8. 保存并结束

每一步显示：

- 状态：`completed`、`failed`、`skipped`、`unknown`
- 对应文件/函数
- 耗时（如果运行事件中包含）
- 输入、输出、错误
- 点击后查看 JSON

### 结构化数据

可展开查看：

- 原始异常
- 校验后的 `ProcurementException`
- `InventorySnapshot`
- `ContractSnapshot`
- `BudgetSnapshot`
- `EvidenceRef[]`
- `ModelRequest`
- `ModelResponse`
- 最终 `PurchaseSuggestion`
- 业务 `AuditEvent[]`

### 默认示例

| ID | 场景 |
|---|---|
| `AN-001` | 标准采购异常，正常完成 |
| `AN-002` | 缺少物料编号，输入校验失败 |
| `AN-006` | guest 角色没有可用证据，模型调用前失败 |
| `SEC-001` | 描述中包含 Prompt Injection，不产生业务写入 |

## 3. 数据来源

### 当前运行：完整事件

页面运行一次分析时，后端创建一个内存 `InMemoryRunEventCollector`，通过可选 `run_event_sink` 收集：

- 步骤是否完成或失败
- 函数引用
- 输入/输出/错误
- 模型请求和响应
- 耗时

这些事件不写入业务审计表。页面刷新或服务重启后不会保留完整 Prompt 和模型原始响应。

### 刷新后：基础时间线

`GET /api/analysis-runs/{task_id}` 从 `TaskRecord` 和 `AuditEvent` 重建基础结果。它能展示：

- 任务结果
- 工具快照
- 证据
- 最终建议
- 审计事件

但无法恢复完整的 `ModelRequest`、`ModelResponse` 和每一步的精确事件，因此刷新后部分步骤显示为 `unknown`。页面会明确提示这是“刷新后的基础时间线”。

## 4. API

```text
GET  /                                     返回 Run Lab 页面
GET  /api/samples                          返回默认示例
POST /api/input-extractions                自然语言 -> 结构化草稿
POST /api/analysis-runs                    运行一次分析，返回完整 AnalysisRunView
GET  /api/analysis-runs/{id}               读取任务，返回基础时间线
POST /api/analysis-runs/{id}/narrative     结构化建议 -> 自然语言摘要
```

自然语言抽取请求：

```json
{
  "text": "张工反馈 MOTOR-42 库存低于安全库存，需要采购 120 件。",
  "model_backend": "higress"
}
```

自然语言摘要请求：

```json
{
  "model_backend": "higress"
}
```

`POST /api/analysis-runs` 请求：

```json
{
  "exception": { "...": "..." },
  "roles": ["procurement_user"],
  "model_backend": "fake",
  "include_content": true
}
```

说明：

- `model_backend` 可为 `fake`、`higress` 或 `null`
- `include_content=false` 时，运行事件中的步骤输入输出会被隐藏；最终结果仍返回
- `exception` 使用原始 JSON，让 Pydantic 校验发生在分析图内部，因此页面能完整展示“输入校验失败”步骤
- 自然语言抽取和自然语言摘要只支持 `higress`；`fake` 会返回明确的 400 错误
- 抽取结果是草稿，不会自动运行分析；用户确认/补全字段后再运行
- 摘要只按结构化建议渲染，不参与业务决策，也不写回
- `trace_url` 在配置 Langfuse 项目/主机后会返回；未配置则为空

## 5. 代码入口

| 文件 | 作用 |
|---|---|
| [api/ui_app.py](../src/agentos/api/ui_app.py) | UI FastAPI 应用、示例接口、分析运行接口、输入抽取和摘要接口 |
| [application/input_extraction.py](../src/agentos/application/input_extraction.py) | 自然语言 -> `ProcurementExceptionDraft` |
| [application/narration.py](../src/agentos/application/narration.py) | 结构化建议 -> 自然语言摘要 |
| [application/run_events.py](../src/agentos/application/run_events.py) | `RunEvent`、事件 sink 和内存收集器 |
| [application/run_view.py](../src/agentos/application/run_view.py) | `RunStepView`、`RunArtifacts`、`AnalysisRunView` 和渲染映射 |
| [static/index.html](../src/agentos/static/index.html) | 页面结构 |
| [static/app.js](../src/agentos/static/app.js) | 表单、API 调用、时间线和 JSON 展示 |
| [static/styles.css](../src/agentos/static/styles.css) | 页面样式 |
| [cli.py](../src/agentos/cli.py) | `serve-ui` 命令 |

## 6. 当前范围与限制

- 只读分析 UI；没有变更、审批和 Outbox 操作
- 角色来自前端选择，仅用于本地 Demo；生产环境必须使用服务端认证
- 不引入 React/Vite/Node 构建链
- 不依赖 Langfuse 才能使用基础时间线；Langfuse 只作为可选 trace 链接
- 完整事件只在当前运行内存中保留
- 页面运行期间每个请求构建一个分析运行时，和 CLI 的一次性运行方式一致
- 自然语言抽取和自然语言摘要依赖 Higress；FakeModel 只支持结构化离线模式
- 自然语言输入抽取的字段需要用户确认；模型抽取的异常类型、时间等可能不准确
- 自然语言摘要没有持久化；刷新后只保留结构化结果和基础时间线

## 7. 测试

```powershell
python -m pytest -q tests/test_ui.py tests/test_input_extraction.py
python -m pytest -q
```

`tests/test_ui.py` 覆盖：

- 页面和静态资源
- 默认示例
- 正常分析完整时间线
- 访客无证据在模型调用前失败
- 缺少物料编号的输入校验失败
- 关闭内容后隐藏模型请求/响应
- 通过 task_id 读取刷新后的基础时间线
- FakeModel 下自然语言接口的明确拒绝

`tests/test_input_extraction.py` 覆盖：

- 自然语言抽取结果和原始文本保留
- 缺失字段和追问
- 非法模型 JSON
- Markdown JSON 围栏
- 结构化建议渲染为自然语言
- 没有建议时拒绝渲染