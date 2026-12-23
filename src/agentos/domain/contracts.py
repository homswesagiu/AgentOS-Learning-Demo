"""采购分析与受治理变更共用的业务契约。

模型输出只是不可信草稿，必须通过 schema、身份和证据校验；变更、审批和
Outbox 对象由系统持有，模型不能把它们作为可执行指令输出。
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    """严格业务模型基类，禁止未声明字段。"""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---- 输入与只读业务快照 ----------------------------------------------------


class ProcurementException(StrictModel):
    """采购异常输入契约。"""
    exception_id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    exception_type: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    requested_by: str = Field(min_length=1)
    occurred_at: datetime
    description: str = Field(min_length=1)


class ProcurementExceptionDraft(StrictModel):
    """自然语言抽取出的采购异常草稿；缺失字段可以为空。"""

    material_id: str | None = None
    exception_type: str | None = None
    quantity: int | None = Field(default=None, gt=0)
    requested_by: str | None = None
    occurred_at: datetime | None = None
    description: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)


class InventorySnapshot(StrictModel):
    """库存只读快照。"""
    material_id: str = Field(min_length=1)
    available_qty: int = Field(ge=0)
    safety_stock: int = Field(ge=0)
    lead_time_days: int = Field(ge=0)
    source: str = Field(default="inventory", min_length=1)


class ContractSnapshot(StrictModel):
    """合同只读快照。"""
    material_id: str = Field(min_length=1)
    supplier: str = Field(min_length=1)
    unit_price: float = Field(gt=0)
    currency: str = Field(default="CNY", min_length=1)
    valid_until: date
    status: str = Field(min_length=1)
    source: str = Field(default="contract", min_length=1)


class BudgetSnapshot(StrictModel):
    """预算只读快照。"""
    material_id: str = Field(min_length=1)
    category: str = Field(min_length=1)
    remaining_budget: float = Field(ge=0)
    threshold: float = Field(ge=0)
    source: str = Field(default="budget", min_length=1)


class EvidenceDocument(StrictModel):
    """证据文档的原始记录。"""
    doc_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    source: str = Field(min_length=1)
    version: str = Field(min_length=1)
    effective_from: date
    effective_to: date | None = None
    permission: str = Field(min_length=1)
    content: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_effective_range(self) -> "EvidenceDocument":
        """校验证据有效期起止顺序。"""
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must not be earlier than effective_from")
        return self


class EvidenceRef(StrictModel):
    """可解析、可追溯的证据引用。"""
    evidence_id: str = Field(min_length=1)
    doc_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    source: str = Field(min_length=1)
    version: str = Field(min_length=1)
    effective_from: date
    effective_to: date | None = None
    permission: str = Field(min_length=1)
    snippet: str = Field(min_length=1)
    locator: str = Field(min_length=1)


# ---- 模型生成的建议：校验前视为不可信 ------------------------------------


class SuggestionDraft(StrictModel):
    """模型被允许输出的建议草稿。"""

    exception_id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    risk_flags: list[str] = Field(default_factory=list)
    data_quality_warnings: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class PurchaseSuggestion(SuggestionDraft):
    """经系统校验并补全标识和证据后的正式建议。"""

    suggestion_id: str = Field(min_length=1)
    version: str = Field(default="1", min_length=1)
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ErrorInfo(StrictModel):
    """结构化错误信息。"""
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    details: list[dict[str, Any]] = Field(default_factory=list)


# ---- 受治理变更、审批、Outbox 与写回结果 ----------------------------------


class BusinessPatch(StrictModel):
    """对采购申请提出的数量变更。"""

    purchase_request_id: str = Field(min_length=1)
    new_quantity: int = Field(gt=0)
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1)


class PurchaseRequestSnapshot(StrictModel):
    """采购申请当前快照。"""
    purchase_request_id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    unit_price: float = Field(gt=0)
    version: int = Field(ge=1)
    status: str = Field(min_length=1)


class User(StrictModel):
    """服务端用户及其角色。"""
    user_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    roles: list[str] = Field(default_factory=list)


class ModelProfile(StrictModel):
    """逻辑模型别名的能力和价格配置。"""
    alias: str = Field(min_length=1)
    role: Literal["primary", "fallback"]
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    context_window_tokens: int = Field(gt=0)
    input_cost_per_million_usd: float | None = Field(default=None, ge=0)
    output_cost_per_million_usd: float | None = Field(default=None, ge=0)


PolicyOutcome = Literal["allow", "deny", "need_approval"]
ChangeStatus = Literal[
    "evaluating",
    "pending_approval",
    "queued",
    "processing",
    "succeeded",
    "denied",
    "rejected",
    "timed_out",
    "manual_review",
    "failed",
]
ApprovalStatus = Literal["pending", "approved", "rejected", "timed_out"]
WriteStatus = Literal[
    "succeeded",
    "retryable_failure",
    "conflict",
    "timed_out",
    "partial",
    "permanent_failure",
]
OutboxStatus = Literal["pending", "processing", "succeeded", "manual_review"]


class PolicyDecision(StrictModel):
    """策略评估结果。"""
    outcome: PolicyOutcome
    reasons: list[str] = Field(default_factory=list)
    requested_amount: float = Field(ge=0)
    policy_version: str = Field(min_length=1)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ApprovalRecord(StrictModel):
    """人工审批记录。"""
    approval_id: str = Field(min_length=1)
    status: ApprovalStatus = "pending"
    requested_at: datetime
    timeout_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None
    reason: str | None = None


class WriteOutcome(StrictModel):
    """ERP 写回结果。"""
    status: WriteStatus
    message: str = Field(min_length=1)
    external_ref: str | None = None
    erp_version: int | None = None
    idempotent_replay: bool = False


class PurchaseRequestChange(StrictModel):
    """受治理的采购申请变更单。"""

    change_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    suggestion_id: str = Field(min_length=1)
    exception_id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    patch: BusinessPatch
    requested_by: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)
    status: ChangeStatus
    trace_id: str = Field(min_length=1)
    policy: PolicyDecision | None = None
    approval: ApprovalRecord | None = None
    outbox_id: str | None = None
    write_result: WriteOutcome | None = None
    failure_reason: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class OutboxEntry(StrictModel):
    """待写回 ERP 的 Outbox 条目。"""
    outbox_id: str = Field(min_length=1)
    change_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    status: OutboxStatus = "pending"
    attempts: int = Field(default=0, ge=0)
    max_attempts: int = Field(ge=1)
    next_attempt_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    lease_until: datetime | None = None
    last_error: str | None = None
    external_ref: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


TaskStatus = Literal["running", "completed", "failed"]


# ---- 任务和接口返回信封 ----------------------------------------------------


class TaskRecord(StrictModel):
    """持久化的任务状态。"""
    task_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    status: TaskStatus
    input_payload: dict[str, Any]
    suggestion: PurchaseSuggestion | None = None
    errors: list[ErrorInfo] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def to_result(self) -> "AnalysisResult":
        """将任务记录转换为 API 返回结果。"""
        return AnalysisResult(
            task_id=self.task_id,
            trace_id=self.trace_id,
            status=self.status,
            suggestion=self.suggestion,
            errors=self.errors,
            warnings=self.warnings,
        )


class AnalysisResult(StrictModel):
    """分析接口返回结果。"""
    task_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    status: TaskStatus
    suggestion: PurchaseSuggestion | None = None
    errors: list[ErrorInfo] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
