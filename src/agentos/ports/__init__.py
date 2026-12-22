"""隔离业务编排与具体适配器的端口（接口）。"""

from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import date, datetime, timezone
from typing import Any, Literal, Mapping, Protocol
from uuid import uuid4

from pydantic import Field

from agentos.domain.contracts import (
    BudgetSnapshot,
    ChangeStatus,
    ContractSnapshot,
    EvidenceRef,
    InventorySnapshot,
    OutboxEntry,
    PolicyDecision,
    ProcurementException,
    PurchaseRequestChange,
    PurchaseRequestSnapshot,
    StrictModel,
    TaskRecord,
    User,
    WriteOutcome,
)


class ChatMessage(StrictModel):
    """发送给模型的一条对话消息。"""
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)


class ModelRequest(StrictModel):
    """一次模型调用请求。"""
    model_alias: str = Field(min_length=1)
    messages: list[ChatMessage]
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModelResponse(StrictModel):
    """模型调用返回结果。"""
    content: str
    model: str | None = None
    usage: dict[str, Any] | None = None
    reasoning: str | None = None


class AuditEvent(StrictModel):
    """业务审计事件。"""
    event_id: str = Field(default_factory=lambda: uuid4().hex)
    trace_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    event_type: str = Field(min_length=1)
    actor: str = Field(default="agentos", min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ModelGateway(Protocol):
    """模型调用端口。"""
    def complete(self, request: ModelRequest) -> ModelResponse:
        """通过配置的网关调用模型。"""


class ProcurementToolGateway(Protocol):
    """F1 使用的只读采购工具端口。"""

    def inventory(self, material_id: str) -> InventorySnapshot:
        """读取库存快照。"""
        ...

    def contract(self, material_id: str) -> ContractSnapshot:
        """读取合同快照。"""
        ...

    def budget(self, material_id: str) -> BudgetSnapshot:
        """读取预算快照。"""
        ...


class EvidenceProvider(Protocol):
    """证据检索端口。"""
    def retrieve(
        self,
        query: str,
        *,
        allowed_roles: set[str],
        as_of: date | None = None,
    ) -> list[EvidenceRef]:
        """检索当前有效且按权限过滤的证据。"""


class TaskStore(Protocol):
    """任务持久化端口。"""
    def save(self, record: TaskRecord) -> None:
        """保存任务记录。"""
        ...

    def get(self, task_id: str) -> TaskRecord | None:
        """按任务 ID 读取任务。"""
        ...


class PolicyDecisionPoint(Protocol):
    """策略评估端口。"""
    def evaluate(self, input_data: Mapping[str, Any]) -> PolicyDecision:
        """评估策略并返回结构化决定。"""


class UserDirectory(Protocol):
    """服务端用户目录端口。"""
    def get_user(self, user_id: str) -> User | None:
        """按用户 ID 读取用户。"""
        ...


class ErpGateway(Protocol):
    """F3 使用的 ERP 边界端口。"""

    def get_purchase_request(self, purchase_request_id: str) -> PurchaseRequestSnapshot:
        """读取采购申请。"""
        ...

    def apply_change(
        self,
        change: PurchaseRequestChange,
        idempotency_key: str,
    ) -> WriteOutcome:
        """幂等应用数量变更。"""
        ...


class ChangeStore(Protocol):
    """变更和 Outbox 持久化端口。"""
    def save_change(self, change: PurchaseRequestChange) -> None:
        """保存变更单。"""
        ...

    def get_change(self, change_id: str) -> PurchaseRequestChange | None:
        """读取变更单。"""
        ...

    def get_change_by_idempotency(
        self, idempotency_key: str
    ) -> PurchaseRequestChange | None:
        """按幂等键读取变更单。"""
        ...

    def list_changes(self, status: ChangeStatus | None = None) -> list[PurchaseRequestChange]:
        """列出变更单。"""
        ...

    def list_active_changes_for_request(
        self, purchase_request_id: str
    ) -> list[PurchaseRequestChange]:
        """列出目标的活跃变更。"""
        ...

    def save_change_and_outbox(
        self,
        change: PurchaseRequestChange,
        entry: OutboxEntry,
    ) -> None:
        """原子保存变更和 Outbox。"""
        ...

    def claim_due_outbox(
        self,
        *,
        now: datetime,
        lease_seconds: float,
        limit: int,
    ) -> list[OutboxEntry]:
        """领取到期 Outbox。"""
        ...

    def get_outbox(self, outbox_id: str) -> OutboxEntry | None:
        """读取 Outbox。"""
        ...


class AuditSink(Protocol):
    """审计写入端口。"""
    def record(self, event: AuditEvent) -> None:
        """追加审计事件。"""
        ...


class TraceSink(Protocol):
    """技术 trace 端口。"""
    def span(
        self,
        name: str,
        attributes: Mapping[str, Any] | None = None,
    ) -> AbstractContextManager[Any]:
        """创建 trace span 上下文。"""
        ...

    def current_trace_id(self) -> str:
        """返回当前 trace ID。"""
        ...


__all__ = [
    "AuditEvent",
    "AuditSink",
    "ChangeStore",
    "ChatMessage",
    "ErpGateway",
    "EvidenceProvider",
    "EvidenceRef",
    "ModelGateway",
    "ModelRequest",
    "ModelResponse",
    "PolicyDecisionPoint",
    "ProcurementToolGateway",
    "TaskStore",
    "TraceSink",
    "UserDirectory",
    "BudgetSnapshot",
    "ContractSnapshot",
    "InventorySnapshot",
    "ProcurementException",
]
