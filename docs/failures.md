# 失败与修复记录

| 日期 | 问题 | 影响 | 处理 |
|---|---|---|---|
| 2026-12-20 | 构造 `PurchaseSuggestion` 时重复传入 `data_quality_warnings` | CLI FakeModel smoke 抛出 `TypeError`，任务未完成 | 合并草稿字段后再补充系统生成字段；补充模型身份不匹配等测试 |
| 2026-12-20 | Windows sandbox 下 `tempfile.TemporaryDirectory` 创建的工作区临时目录无法写入 | 测试的 SQLite 和工具数据初始化失败 | 测试改用 `var/test-tmp` 下的显式唯一目录；不依赖系统临时目录 |
| 2026-12-20 | 起初当前环境无法联网安装 `pytest` 和 `langgraph-checkpoint-sqlite` | 无法使用约定的 pytest 和官方 SQLite checkpointer | F1 先用标准库 `unittest`；任务状态由 SQLite `TaskStore` 持久化。之后已安装 `pytest 9.2.0` 和 `langgraph-checkpoint-sqlite 3.2.0`，F3 使用 SQLite checkpointer |
| 2026-12-20 | PowerShell 执行策略禁止直接运行 `.ps1` 验证脚本 | 首次验证脚本无法启动 | 改为 Python 验证脚本 `scripts/verify_f1.py` 和 `scripts/live_higress_smoke.py` |
| 2026-12-20 | 本机 8080 被 Jenkins 占用，Higress 容器的 8080 映射到宿主 8090 | 应用把请求打到 Jenkins，返回 403 `PermissionDeniedError`，响应体为 `No valid crumb` | 将 `HIGRESS_BASE_URL` 改为 `http://localhost:8090/v1`；403 消失，请求到达 Higress |
| 2026-12-20 | AI 路由模型匹配使用前缀匹配 `*` | `procurement-analysis` 不匹配，返回 404 `NotFoundError` | 调整模型匹配规则（精确匹配 `procurement-analysis` 或能匹配它的前缀）后，真实 smoke 通过 |
| 2026-12-20 | 当前环境未安装 `llama_index`，且无法联网安装依赖 | F2 无法使用 LlamaIndex 组装检索 | 使用已安装的 Chroma + 本地确定性哈希向量实现 `EvidenceProvider`；保留端口，LlamaIndex 记录为延期项 D-002 |
| 2026-12-20 | winget 安装 OPA 后当前 shell 的 PATH 未刷新 | 当前终端暂时找不到 `opa` 命令 | `OpaPolicyDecisionPoint` 同时搜索 PATH 和 winget 包目录，也支持 `OPA_PATH`；新终端可使用 `opa version` |
| 2026-12-21 | FastAPI 默认生成 OpenAPI 3.1，Higress `openapiToMcpserver` 拒绝数值型 `exclusiveMinimum` | F4 转换 OpenAPI 失败 | 导出时把版本固定为 3.0.3，并把数值型 `exclusiveMinimum`/`exclusiveMaximum` 归一化为 OpenAPI 3.0 形式，再交给转换器 |
| 2026-12-21 | Higress fallback 模型配置使用显示名 `Kimi K3.1 Pro`；DeepSeek Flash 对 temperature 有约束 | Kimi 上游返回 404；temperature=0 时 provider 返回 400 | fallback 使用官方模型 ID `kimi-k3.1-pro`，主模型显式映射 `deepseek-flash`，应用网关使用 `temperature=1.0`；增加受控 failover 验证 |
| 2026-12-21 | F4 首次增加 Ingress/WasmPlugin 后未重启 Higress，MCP POST 返回 404 | `/agentos-tools/sse` 能建立 SSE，但会话消息端点未识别到插件 | 重启 Higress 加载新资源；随后 `tools/list` 和 `tools/call` 通过 |
| 2026-12-21 | 创建 MCP 路由的早期请求中服务器返回 410/连接中断（provider/启动竞态） | 个别 live 请求失败 | 确认 provider 与网关启动状态后重试；在 failover 验证脚本中增加连接错误重试和 `finally` 配置恢复 |
| 2026-12-21 | 最初 Node 22.15.1 低于 Promptfoo 0.128 要求；降级到 0.120 又遇到 `better-sqlite3` 预编译下载失败和 native build 缺 Visual Studio | Promptfoo 无法安装/启动 | 更新 Node 到 26.15.1，重新安装 Promptfoo 0.128.0；CLI 和评测运行正常 |
| 2026-12-21 | Promptfoo redteam 在本地非交互环境首次运行要求工作邮箱验证 | redteam 无法继续 | 使用 Promptfoo 的 CI 模式 `CI=1`（对应 CI 占位邮箱）运行非交互红队扫描；在文档中记录该运行方式 |
| 2026-12-21 | redteam 生成文件输出到 `var/` 时，目标 Python provider 被按输出目录解析，找不到 `redteam_provider.py` | 红队 2 个 tests 变为 provider error | 将生成文件放在 `evals/` 相对目录，目标 provider 恢复正常 |
| 2026-12-21 | 第一次 redteam 的 `hijacking` 案例 grader 响应无法解析，返回 2/3 通过 | 非目标失败，但影响红队报告可读性 | 目标正确拒绝越权请求；重跑后 3/3 通过，记录为 LLM grader 随机性/已知失败样本 |
| 2026-12-21 | Langfuse `.env` 中 secret 值被全大写保存，API 返回 401 | OTLP/查询无法认证 | 将本地 `.env` secret 值规范为小写（不输出密钥）；认证和 OTLP 导出恢复 |
| 2026-12-21 | Langfuse Cloud 旧 `/api/public/traces` 已移除，返回 410 | 无法按旧接口查询 trace | 改用 `GET /api/public/v2/observations`，按 traceId 和字段组读取 observation 行 |
| 2026-12-21 | 初版 Langfuse 项目没有模型价格，API key 又缺少 `models:CUD` 权限 | generation 的 token 有值但成本为空 | 初版在 `ModelProfile` 中维护 USD 估算费率并由应用写入 `cost_details`；后续在 Langfuse 配置模型价格后切换为 Langfuse 推断成本 |
| 2026-12-21 | Langfuse 自定义模型定义使用带中文说明的 usage key，且 Offpeak tier 的 input 价格和 metadata key 配置错误 | 缓存命中/低峰价格无法匹配，可能导致成本为空或错误 | `input`、`input_cached_tokens`、`output` 使用精确 key；Offpeak 条件改为 metadata key `pricing_period`、值 `offpeak`，`input` 修正为 `$0.15/M` |
| 2026-12-21 | 应用 `cost_details` 会优先于 Langfuse 模型定价，导致新配置不生效 | 成本仍来自旧的应用估算 | 应用 live 配置的 ModelProfile 成本字段置空，停止发送 `cost_details`；上报缓存 usage 和 `pricing_period`，Langfuse 推断成本生效 |
| 2026-12-21 | 在应用代码中硬编码模型名/价期规则触发 provider-neutral 边界测试 | `test_application_source_has_no_provider_specific_name` 失败 | 价期规则移到 `data/fake/pricing_periods.json`，应用只接收通用 `pricing_rules`；未命中/命中缓存通过上游 usage 字段映射 |
| 2026-12-21 | Promptfoo provider 使用系统临时目录创建 SQLite，在当前 workspace-write 沙箱下无法打开数据库 | `test_fake_analysis_summary_matches_assertions` 失败 | 改为在项目 `var/test-tmp` 下用唯一目录名创建 SQLite；红队 provider 同步修改 |
