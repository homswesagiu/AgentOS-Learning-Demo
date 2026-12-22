# F2 验收记录：证据检索

- 状态：已完成
- 日期：2026-12-20
- 相关：[学习计划](../AgentOS-Demo-学习计划.md)、[测试策略](test-strategy.md)、[架构说明](architecture.md)、[F2 延期项](deferred.md)

## 1. 目标

在 F1 只读分析的基础上增加证据管理：

- `EvidenceRef` 包含来源、版本、有效期、权限、片段和可解析 locator；
- 检索制度文档，并按调用者角色、版本和有效期过滤；
- 模型只能引用实际检索到的证据；
- 无有效证据时明确拒答，不编造；
- 不增加任何写回能力。

## 2. 实现说明

- 文档库：`data/fake/knowledge_documents.json`，共 7 篇 fake 制度文档，包含重复文档的多版本、过期版本、经理专属文档。
- 检索：当前环境缺 LlamaIndex，使用 Chroma + `LocalHashingEmbedder`（字符 n-gram / ASCII token 的确定性特征哈希）作离线基线；`EvidenceProvider` 端口保留替换能力。
- 过滤：
  - 权限：调用者角色集合；支持 `public` 角色；默认角色 `procurement_user`；
  - 有效期：`effective_from <= as_of <= effective_to`；
  - 版本：同一 `doc_id` 只选用当前有效的最新版本；
  - 相似度：默认阈值 0.1，避免无关查询返回证据。
- 模型引用：模型输出 `evidence_ids`；后端只接受检索结果中存在的 ID。空引用或未知引用将使任务失败。
- 无证据：检索结果为空时返回 `EVIDENCE_NOT_FOUND`，不调用模型。

## 3. 验收场景

1. **正常场景**：建议包含非空 `evidence` 列表，每个引用都能解析到来源、版本、片段和 locator。
2. **过期版本**：当前日期查询时，过期的价格规范 v1 不进入证据，使用 v2。
3. **角色权限**：`procurement_user` 看不到 `procurement_manager` 专属文档；经理角色可以检索。
4. **无证据**：`guest` 角色无法获得文档，任务在模型调用前失败，错误码为 `EVIDENCE_NOT_FOUND`。
5. **无关查询**：相似度阈值拒绝无关查询，返回空证据。
6. **引用校验**：模型空引用或引用未知 `evidence_id` 时，任务失败，不产生建议。
7. **真实 Higress smoke**：真实模型返回带证据引用的结构化建议，验证通过。

## 4. 验证证据

- `python scripts/verify_f2.py`：离线测试 31 个，30 个通过，1 个真实 smoke 在离线入口按预期跳过；
- `python scripts/live_higress_smoke.py`：真实 Higress smoke 通过（`OK`），且断言建议包含可解析证据；
- 具体测试：`tests/test_f2_evidence.py`，涵盖版本、角色、阈值、无证据拒答和引用校验。

## 5. 已知限制

- 检索为本地哈希向量基线，不是语义向量检索；LlamaIndex 接入记录在 [延期项](deferred.md)。
- 证据权限使用简单的单字符串 permission 模型，角色层级和细粒度授权将在后续治理切片补充。
- 尚未实现重排、混合检索、查询改写和多租户知识库隔离。
- 本切片仍为只读，不涉及审批和写回。
