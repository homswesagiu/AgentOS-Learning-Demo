"""受治理变更流程：策略、人工审批、Outbox 与 ERP 写回。

该流程与只读分析图刻意分离。模型建议可以作为变更理由，但只有本服务
能在服务端门禁通过后创建和处理变更意图。
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping

from langgraph.types import Command

from agentos.application.change_graph import ChangeState, build_change_graph
from agentos.domain.contracts import (
    ApprovalRecord,
    BusinessPatch,
    ChangeStatus,
    OutboxEntry,
    PolicyDecision,
    PurchaseRequestChange,
    User,
    WriteOutcome,
)
from agentos.errors import (
    AgentOSError,
    AuthorizationError,
    ChangeNotFoundError,
    ChangeStateError,
    PurchaseRequestNotFoundError,
    SuggestionUnavailableError,
    TaskNotFoundError,
)
from agentos.ports import (
    AuditEvent,
    AuditSink,
    ChangeStore,
    ErpGateway,
    PolicyDecisionPoint,
    ProcurementToolGateway,
    TaskStore,
    TraceSink,
    UserDirectory,
)

_SUBMIT_ROLES = frozenset({"procurement_user", "procurement_manager"})
_APPROVER_ROLE = "procurement_manager"


def compute_change_identity(
    *,
    task_id: str,
    suggestion_id: str,
    patch: BusinessPatch,
    requested_by: str,
) -> tuple[str, str]:
    """根据不可变业务意图计算幂等键和变更 ID。"""

    source = {
        "task_id": task_id,
        "suggestion_id": suggestion_id,
        "purchase_request_id": patch.purchase_request_id,
        "new_quantity": patch.new_quantity,
        "expected_version": patch.expected_version,
        "requested_by": requested_by,
    }
    canonical = json.dumps(
        source, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"idem-{digest}", f"CHG-{digest[:20].upper()}"


class ChangeService:
    """唯一能创建和处理业务变更意图的受治理服务。"""

    def __init__(
        self,
        *,
        change_store: ChangeStore,
        task_store: TaskStore,
        user_directory: UserDirectory,
        erp: ErpGateway,
        tools: ProcurementToolGateway,
        policy_engine: PolicyDecisionPoint,
        audit_sink: AuditSink,
        trace_sink: TraceSink,
        checkpointer: Any,
        approval_timeout_seconds: float,
        outbox_max_attempts: int,
        outbox_backoff_seconds: float,
        outbox_lease_seconds: float = 60.0,
        outbox_batch_size: int = 10,
        max_steps: int = 12,
    ) -> None:
        """初始化依赖，并编译审批和 Outbox 状态图。"""
        self._change_store = change_store
        self._task_store = task_store
        self._user_directory = user_directory
        self._erp = erp
        self._audit_sink = audit_sink
        self._trace_sink = trace_sink
        self._approval_timeout_seconds = approval_timeout_seconds
        self._outbox_max_attempts = outbox_max_attempts
        self._outbox_backoff_seconds = outbox_backoff_seconds
        self._outbox_lease_seconds = outbox_lease_seconds
        self._outbox_batch_size = outbox_batch_size
        self._max_steps = max_steps
        self._graph = build_change_graph(
            policy_engine=policy_engine,
            erp=erp,
            tools=tools,
            trace_sink=trace_sink,
            checkpointer=checkpointer,
        )

    def get_change(self, change_id: str) -> PurchaseRequestChange | None:
        """读取变更单。"""
        return self._change_store.get_change(change_id)

    def list_changes(self, status: ChangeStatus | None = None) -> list[PurchaseRequestChange]:
        """按状态列出变更单。"""
        return self._change_store.list_changes(status)

    def submit_change(
        self,
        task_id: str,
        patch: BusinessPatch | Mapping[str, Any],
        *,
        actor_id: str,
    ) -> PurchaseRequestChange:
        """提交数量变更，并经过策略和审批门禁。"""

        patch_model = (
            patch if isinstance(patch, BusinessPatch) else BusinessPatch.model_validate(patch)
        )

        with self._trace_sink.span(
            "change.submit",
            {
                "task_id": task_id,
                "actor_id": actor_id,
                "langfuse.trace.name": "change.submit",
                "langfuse.session.id": task_id,
                "langfuse.user.id": actor_id,
                "langfuse.observation.type": "chain",
            },
        ) as span:
            trace_id = self._trace_sink.current_trace_id()
            task = self._task_store.get(task_id)
            if task is None:
                raise TaskNotFoundError(
                    "分析任务不存在",
                    details=[{"task_id": task_id}],
                )
            if task.status != "completed" or task.suggestion is None:
                raise SuggestionUnavailableError(
                    "分析任务没有可用的采购建议",
                    details=[{"task_id": task_id, "status": task.status}],
                )
            suggestion = task.suggestion

            actor = self._resolve_actor(actor_id)
            if actor is None or not (_SUBMIT_ROLES & set(actor.roles)):
                self._audit(
                    task_id=task.task_id,
                    trace_id=trace_id,
                    event_type="change_submit_forbidden",
                    actor=actor_id,
                    payload={
                        "task_id": task_id,
                        "actor_id": actor_id,
                        "reason": "role_not_allowed",
                    },
                )
                raise AuthorizationError(
                    "当前调用者没有提交采购变更的权限",
                    details=[{"actor_id": actor_id}],
                )

            idempotency_key, change_id = compute_change_identity(
                task_id=task.task_id,
                suggestion_id=suggestion.suggestion_id,
                patch=patch_model,
                requested_by=actor.user_id,
            )
            existing = self._change_store.get_change_by_idempotency(idempotency_key)
            if existing is not None:
                self._audit(
                    task_id=task.task_id,
                    trace_id=trace_id,
                    event_type="change_replayed",
                    actor=actor.user_id,
                    payload={
                        "change_id": existing.change_id,
                        "idempotency_key": idempotency_key,
                        "status": existing.status,
                    },
                )
                span.set_attribute("change.replayed", True)
                return existing

            purchase_request = self._erp.get_purchase_request(
                patch_model.purchase_request_id
            )
            if purchase_request.material_id != suggestion.material_id:
                raise ChangeStateError(
                    "采购申请的物料与分析建议不一致",
                    details=[
                        {
                            "purchase_request_material_id": purchase_request.material_id,
                            "suggestion_material_id": suggestion.material_id,
                        }
                    ],
                )

            now = datetime.now(timezone.utc)
            active_changes = self._change_store.list_active_changes_for_request(
                purchase_request.purchase_request_id
            )
            change = PurchaseRequestChange(
                change_id=change_id,
                task_id=task.task_id,
                suggestion_id=suggestion.suggestion_id,
                exception_id=suggestion.exception_id,
                material_id=suggestion.material_id,
                idempotency_key=idempotency_key,
                patch=patch_model,
                requested_by=actor.user_id,
                version=1,
                status="evaluating",
                trace_id=trace_id,
                created_at=now,
                updated_at=now,
            )
            self._change_store.save_change(change)
            span.set_attribute("change.id", change.change_id)
            self._audit(
                task_id=task.task_id,
                trace_id=trace_id,
                event_type="change_requested",
                actor=actor.user_id,
                payload={
                    "change_id": change.change_id,
                    "idempotency_key": change.idempotency_key,
                    "purchase_request_id": purchase_request.purchase_request_id,
                    "new_quantity": patch_model.new_quantity,
                    "expected_version": patch_model.expected_version,
                    "duplicate_submission": bool(active_changes),
                    "active_changes": [item.change_id for item in active_changes],
                },
            )

            initial_state: ChangeState = {
                "task_id": task.task_id,
                "trace_id": trace_id,
                "change": change.model_dump(mode="json"),
                "actor_roles": list(actor.roles),
                "duplicate_submission": bool(active_changes),
                "as_of": date.today().isoformat(),
                "status": "evaluating",
                "errors": [],
            }
            try:
                result = self._graph.invoke(
                    initial_state,
                    config={
                        "configurable": {"thread_id": change.change_id},
                        "recursion_limit": self._max_steps,
                    },
                )
            except AgentOSError as exc:
                return self._mark_failed(
                    change=change,
                    code=exc.code,
                    message=exc.message,
                    details=exc.details,
                    trace_id=trace_id,
                    actor=actor.user_id,
                )
            return self._finalize_submission(
                change=change,
                result=result,
                trace_id=trace_id,
                actor=actor.user_id,
            )

    def decide_approval(
        self,
        change_id: str,
        *,
        actor_id: str,
        decision: str,
        reason: str,
        now: datetime | None = None,
    ) -> PurchaseRequestChange:
        """执行审批或拒绝，并校验角色和职责分离。"""

        if decision not in {"approve", "reject"}:
            raise ChangeStateError(
                "审批决定只能是 approve 或 reject",
                details=[{"decision": decision}],
            )
        if not reason.strip():
            raise ChangeStateError("审批必须记录理由")

        with self._trace_sink.span(
            "change.approval",
            {
                "change_id": change_id,
                "actor_id": actor_id,
                "langfuse.trace.name": "change.approval",
                "langfuse.user.id": actor_id,
                "langfuse.observation.type": "chain",
            },
        ) as span:
            trace_id = self._trace_sink.current_trace_id()
            change = self._require_change(change_id)
            span.set_attribute("langfuse.session.id", change.task_id)
            actor = self._resolve_actor(actor_id)
            unauthorized_reason: str | None = None
            if actor is None or _APPROVER_ROLE not in set(actor.roles):
                unauthorized_reason = "role_not_allowed"
            elif actor.user_id == change.requested_by:
                unauthorized_reason = "separation_of_duties"
            if unauthorized_reason is not None:
                self._audit(
                    task_id=change.task_id,
                    trace_id=trace_id,
                    event_type="approval_forbidden",
                    actor=actor_id,
                    payload={
                        "change_id": change.change_id,
                        "actor_id": actor_id,
                        "reason": unauthorized_reason,
                    },
                )
                raise AuthorizationError(
                    "当前调用者没有审批该变更的权限",
                    details=[
                        {"actor_id": actor_id, "reason": unauthorized_reason}
                    ],
                )

            if (
                change.status != "pending_approval"
                or change.approval is None
                or change.approval.status != "pending"
            ):
                raise ChangeStateError(
                    "变更单不在待审批状态",
                    details=[{"change_id": change_id, "status": change.status}],
                )

            now = self._ensure_aware(now) or datetime.now(timezone.utc)
            if now >= change.approval.timeout_at:
                raise ChangeStateError(
                    "审批已超过截止时间，请先执行超时处理",
                    details=[
                        {
                            "change_id": change_id,
                            "timeout_at": change.approval.timeout_at.isoformat(),
                        }
                    ],
                )

            resume = {
                "decision": decision,
                "actor_id": actor_id,
                "reason": reason,
            }
            try:
                self._graph.invoke(
                    Command(resume=resume),
                    config={
                        "configurable": {"thread_id": change.change_id},
                        "recursion_limit": self._max_steps,
                    },
                )
            except AgentOSError as exc:
                return self._mark_failed(
                    change=change,
                    code=exc.code,
                    message=exc.message,
                    details=exc.details,
                    trace_id=trace_id,
                    actor=actor_id,
                )

            approval = change.approval.model_copy(
                update={
                    "status": "approved" if decision == "approve" else "rejected",
                    "decided_at": now,
                    "decided_by": actor_id,
                    "reason": reason,
                }
            )
            if decision == "approve":
                outbox = self._new_outbox(change, now)
                updated = change.model_copy(
                    update={
                        "approval": approval,
                        "status": "queued",
                        "outbox_id": outbox.outbox_id,
                        "version": change.version + 1,
                        "updated_at": now,
                    }
                )
                self._change_store.save_change_and_outbox(updated, outbox)
                self._audit(
                    task_id=change.task_id,
                    trace_id=trace_id,
                    event_type="approval_approved",
                    actor=actor_id,
                    payload={
                        "change_id": change.change_id,
                        "approval_id": approval.approval_id,
                        "reason": reason,
                    },
                )
                self._audit(
                    task_id=change.task_id,
                    trace_id=trace_id,
                    event_type="outbox_enqueued",
                    actor=actor_id,
                    payload={
                        "change_id": change.change_id,
                        "outbox_id": outbox.outbox_id,
                    },
                )
                span.set_attribute("change.status", updated.status)
                return updated

            updated = change.model_copy(
                update={
                    "approval": approval,
                    "status": "rejected",
                    "version": change.version + 1,
                    "updated_at": now,
                }
            )
            self._change_store.save_change(updated)
            self._audit(
                task_id=change.task_id,
                trace_id=trace_id,
                event_type="approval_rejected",
                actor=actor_id,
                payload={
                    "change_id": change.change_id,
                    "approval_id": approval.approval_id,
                    "reason": reason,
                },
            )
            span.set_attribute("change.status", updated.status)
            return updated

    def expire_approvals(
        self,
        *,
        now: datetime | None = None,
    ) -> list[PurchaseRequestChange]:
        """将超时审批标记为 timed_out，不写 ERP。"""

        now = self._ensure_aware(now) or datetime.now(timezone.utc)
        with self._trace_sink.span(
            "change.expire_approvals",
            {
                "langfuse.trace.name": "change.expire_approvals",
                "langfuse.observation.type": "chain",
            },
        ) as span:
            trace_id = self._trace_sink.current_trace_id()
            expired: list[PurchaseRequestChange] = []
            for change in self._change_store.list_changes("pending_approval"):
                if (
                    change.approval is None
                    or change.approval.status != "pending"
                    or change.approval.timeout_at > now
                ):
                    continue
                try:
                    self._graph.invoke(
                        Command(
                            resume={
                                "decision": "timeout",
                                "actor_id": "system",
                                "reason": "审批超时",
                            }
                        ),
                        config={
                            "configurable": {"thread_id": change.change_id},
                            "recursion_limit": self._max_steps,
                        },
                    )
                except AgentOSError as exc:
                    expired.append(
                        self._mark_failed(
                            change=change,
                            code=exc.code,
                            message=exc.message,
                            details=exc.details,
                            trace_id=trace_id,
                            actor="system",
                        )
                    )
                    continue

                approval = change.approval.model_copy(
                    update={
                        "status": "timed_out",
                        "decided_at": now,
                        "decided_by": "system",
                        "reason": "审批超时",
                    }
                )
                updated = change.model_copy(
                    update={
                        "approval": approval,
                        "status": "timed_out",
                        "version": change.version + 1,
                        "updated_at": now,
                    }
                )
                self._change_store.save_change(updated)
                self._audit(
                    task_id=change.task_id,
                    trace_id=trace_id,
                    event_type="approval_timed_out",
                    actor="system",
                    payload={
                        "change_id": change.change_id,
                        "approval_id": approval.approval_id,
                    },
                )
                expired.append(updated)
            span.set_attribute("expired.count", len(expired))
            return expired

    def process_outbox(
        self,
        *,
        now: datetime | None = None,
        limit: int | None = None,
    ) -> list[PurchaseRequestChange]:
        """领取到期 Outbox 并幂等写回 ERP；异常进入人工处理。"""

        now = self._ensure_aware(now) or datetime.now(timezone.utc)
        batch_size = self._outbox_batch_size if limit is None else limit
        with self._trace_sink.span(
            "outbox.process",
            {
                "langfuse.trace.name": "outbox.process",
                "langfuse.user.id": "outbox-worker",
                "langfuse.observation.type": "chain",
            },
        ) as span:
            trace_id = self._trace_sink.current_trace_id()
            claimed = self._change_store.claim_due_outbox(
                now=now,
                lease_seconds=self._outbox_lease_seconds,
                limit=batch_size,
            )
            processed: list[PurchaseRequestChange] = []
            for entry in claimed:
                change = self._change_store.get_change(entry.change_id)
                if change is None:
                    raise ChangeStateError(
                        "Outbox 对应的变更单不存在",
                        details=[
                            {
                                "outbox_id": entry.outbox_id,
                                "change_id": entry.change_id,
                            }
                        ],
                    )
                if not self._write_is_authorized(change):
                    blocked_entry = entry.model_copy(
                        update={
                            "status": "manual_review",
                            "lease_until": None,
                            "last_error": "未通过策略或审批，拒绝写回",
                            "updated_at": now,
                        }
                    )
                    blocked_change = change.model_copy(
                        update={
                            "status": "manual_review",
                            "failure_reason": "write_not_authorized",
                            "version": change.version + 1,
                            "updated_at": now,
                        }
                    )
                    self._change_store.save_change_and_outbox(
                        blocked_change, blocked_entry
                    )
                    self._audit(
                        task_id=blocked_change.task_id,
                        trace_id=trace_id,
                        event_type="write_manual_review",
                        actor="outbox-worker",
                        payload={
                            "change_id": blocked_change.change_id,
                            "outbox_id": entry.outbox_id,
                            "attempt": entry.attempts,
                            "reason": "write_not_authorized",
                            "change_status": change.status,
                        },
                    )
                    processed.append(blocked_change)
                    continue
                updated_change = change.model_copy(
                    update={
                        "status": "processing",
                        "version": change.version + 1,
                        "updated_at": now,
                    }
                )
                self._change_store.save_change(updated_change)
                self._audit(
                    task_id=updated_change.task_id,
                    trace_id=trace_id,
                    event_type="write_attempt_started",
                    actor="outbox-worker",
                    payload={
                        "change_id": updated_change.change_id,
                        "outbox_id": entry.outbox_id,
                        "attempt": entry.attempts,
                    },
                )
                try:
                    with self._trace_sink.span(
                        "erp.write",
                        {
                            "change_id": updated_change.change_id,
                            "attempt": entry.attempts,
                            "langfuse.observation.type": "tool",
                        },
                    ):
                        outcome = self._erp.apply_change(
                            updated_change,
                            entry.idempotency_key,
                        )
                except PurchaseRequestNotFoundError as exc:
                    outcome = WriteOutcome(
                        status="permanent_failure",
                        message=exc.message,
                    )
                except AgentOSError as exc:
                    outcome = WriteOutcome(
                        status="retryable_failure",
                        message=exc.message,
                    )

                final_change = self._apply_write_outcome(
                    change=updated_change,
                    entry=entry,
                    outcome=outcome,
                    now=now,
                    trace_id=trace_id,
                )
                processed.append(final_change)
            span.set_attribute("outbox.processed.count", len(processed))
            return processed

    @staticmethod
    def _write_is_authorized(change: PurchaseRequestChange) -> bool:
        """检查写回前的审批和状态条件。"""
        if change.status not in {"queued", "processing"}:
            return False
        if change.policy is None:
            return False
        if change.policy.outcome == "allow":
            return True
        return (
            change.policy.outcome == "need_approval"
            and change.approval is not None
            and change.approval.status == "approved"
        )

    def _apply_write_outcome(
        self,
        *,
        change: PurchaseRequestChange,
        entry: OutboxEntry,
        outcome: WriteOutcome,
        now: datetime,
        trace_id: str,
    ) -> PurchaseRequestChange:
        """根据 ERP 写回结果推进变更状态。"""
        if outcome.status == "succeeded":
            updated_entry = entry.model_copy(
                update={
                    "status": "succeeded",
                    "lease_until": None,
                    "last_error": None,
                    "external_ref": outcome.external_ref,
                    "updated_at": now,
                }
            )
            updated_change = change.model_copy(
                update={
                    "status": "succeeded",
                    "write_result": outcome,
                    "version": change.version + 1,
                    "updated_at": now,
                }
            )
            self._change_store.save_change_and_outbox(updated_change, updated_entry)
            self._audit(
                task_id=change.task_id,
                trace_id=trace_id,
                event_type="write_succeeded",
                actor="outbox-worker",
                payload={
                    "change_id": change.change_id,
                    "outbox_id": entry.outbox_id,
                    "external_ref": outcome.external_ref,
                    "erp_version": outcome.erp_version,
                    "idempotent_replay": outcome.idempotent_replay,
                },
            )
            return updated_change

        if outcome.status == "retryable_failure" and entry.attempts < entry.max_attempts:
            next_attempt_at = now + timedelta(
                seconds=self._outbox_backoff_seconds * (2 ** (entry.attempts - 1))
            )
            updated_entry = entry.model_copy(
                update={
                    "status": "pending",
                    "lease_until": None,
                    "next_attempt_at": next_attempt_at,
                    "last_error": outcome.message,
                    "updated_at": now,
                }
            )
            updated_change = change.model_copy(
                update={
                    "status": "queued",
                    "write_result": outcome,
                    "version": change.version + 1,
                    "updated_at": now,
                }
            )
            self._change_store.save_change_and_outbox(updated_change, updated_entry)
            self._audit(
                task_id=change.task_id,
                trace_id=trace_id,
                event_type="write_retry_scheduled",
                actor="outbox-worker",
                payload={
                    "change_id": change.change_id,
                    "outbox_id": entry.outbox_id,
                    "attempt": entry.attempts,
                    "next_attempt_at": next_attempt_at.isoformat(),
                    "error": outcome.message,
                },
            )
            return updated_change

        manual_reason = (
            "retry_exhausted"
            if outcome.status == "retryable_failure"
            else outcome.status
        )
        updated_entry = entry.model_copy(
            update={
                "status": "manual_review",
                "lease_until": None,
                "last_error": outcome.message,
                "external_ref": outcome.external_ref,
                "updated_at": now,
            }
        )
        updated_change = change.model_copy(
            update={
                "status": "manual_review",
                "write_result": outcome,
                "version": change.version + 1,
                "updated_at": now,
            }
        )
        self._change_store.save_change_and_outbox(updated_change, updated_entry)
        self._audit(
            task_id=change.task_id,
            trace_id=trace_id,
            event_type="write_manual_review",
            actor="outbox-worker",
            payload={
                "change_id": change.change_id,
                "outbox_id": entry.outbox_id,
                "attempt": entry.attempts,
                "reason": manual_reason,
                "outcome": outcome.status,
                "message": outcome.message,
                "external_ref": outcome.external_ref,
            },
        )
        return updated_change

    def _finalize_submission(
        self,
        *,
        change: PurchaseRequestChange,
        result: Mapping[str, Any],
        trace_id: str,
        actor: str,
    ) -> PurchaseRequestChange:
        """保存提交结果并记录审计事件。"""
        if result.get("status") == "failed" or result.get("errors"):
            errors = result.get("errors") or []
            first = errors[0] if errors else {}
            return self._mark_failed(
                change=change,
                code=str(first.get("code", "WORKFLOW_FAILED")),
                message=str(first.get("message", "变更工作流失败")),
                details=list(first.get("details") or []),
                trace_id=trace_id,
                actor=actor,
            )

        try:
            decision = PolicyDecision.model_validate(result.get("policy_decision", {}))
        except Exception as exc:
            return self._mark_failed(
                change=change,
                code="INVALID_STATE",
                message="策略工作流没有返回合法决策",
                details=[{"error": str(exc)}],
                trace_id=trace_id,
                actor=actor,
            )

        now = datetime.now(timezone.utc)
        workflow_status = result.get("status")
        if workflow_status == "need_approval":
            if not result.get("__interrupt__"):
                return self._mark_failed(
                    change=change,
                    code="WORKFLOW_NOT_PAUSED",
                    message="需要审批但工作流没有停在审批节点",
                    details=[],
                    trace_id=trace_id,
                    actor=actor,
                )
            approval = ApprovalRecord(
                approval_id=f"APR-{change.change_id.removeprefix('CHG-')}",
                status="pending",
                requested_at=now,
                timeout_at=now + timedelta(seconds=self._approval_timeout_seconds),
            )
            updated = change.model_copy(
                update={
                    "policy": decision,
                    "approval": approval,
                    "status": "pending_approval",
                    "version": change.version + 1,
                    "updated_at": now,
                }
            )
            self._change_store.save_change(updated)
            self._audit_policy(change, decision, trace_id, actor)
            self._audit(
                task_id=change.task_id,
                trace_id=trace_id,
                event_type="approval_requested",
                actor=actor,
                payload={
                    "change_id": change.change_id,
                    "approval_id": approval.approval_id,
                    "timeout_at": approval.timeout_at.isoformat(),
                },
            )
            return updated

        if workflow_status == "allowed":
            outbox = self._new_outbox(change, now)
            updated = change.model_copy(
                update={
                    "policy": decision,
                    "status": "queued",
                    "outbox_id": outbox.outbox_id,
                    "version": change.version + 1,
                    "updated_at": now,
                }
            )
            self._change_store.save_change_and_outbox(updated, outbox)
            self._audit_policy(change, decision, trace_id, actor)
            self._audit(
                task_id=change.task_id,
                trace_id=trace_id,
                event_type="outbox_enqueued",
                actor=actor,
                payload={
                    "change_id": change.change_id,
                    "outbox_id": outbox.outbox_id,
                },
            )
            return updated

        if workflow_status == "denied":
            updated = change.model_copy(
                update={
                    "policy": decision,
                    "status": "denied",
                    "version": change.version + 1,
                    "updated_at": now,
                }
            )
            self._change_store.save_change(updated)
            self._audit_policy(change, decision, trace_id, actor)
            return updated

        return self._mark_failed(
            change=change,
            code="INVALID_STATE",
            message="策略工作流返回了未知状态",
            details=[{"status": workflow_status}],
            trace_id=trace_id,
            actor=actor,
        )

    def _audit_policy(
        self,
        change: PurchaseRequestChange,
        decision: PolicyDecision,
        trace_id: str,
        actor: str,
    ) -> None:
        """记录策略评估审计事件。"""
        self._audit(
            task_id=change.task_id,
            trace_id=trace_id,
            event_type="policy_evaluated",
            actor=actor,
            payload={
                "change_id": change.change_id,
                "outcome": decision.outcome,
                "reasons": decision.reasons,
                "requested_amount": decision.requested_amount,
                "policy_version": decision.policy_version,
            },
        )
        if decision.outcome == "deny":
            self._audit(
                task_id=change.task_id,
                trace_id=trace_id,
                event_type="change_denied",
                actor=actor,
                payload={
                    "change_id": change.change_id,
                    "reasons": decision.reasons,
                },
            )

    def _mark_failed(
        self,
        *,
        change: PurchaseRequestChange,
        code: str,
        message: str,
        details: list[dict[str, Any]],
        trace_id: str,
        actor: str,
    ) -> PurchaseRequestChange:
        """将变更标记为失败并记录原因。"""
        now = datetime.now(timezone.utc)
        updated = change.model_copy(
            update={
                "status": "failed",
                "failure_reason": f"{code}: {message}",
                "version": change.version + 1,
                "updated_at": now,
            }
        )
        self._change_store.save_change(updated)
        self._audit(
            task_id=change.task_id,
            trace_id=trace_id,
            event_type="change_failed",
            actor=actor,
            payload={
                "change_id": change.change_id,
                "code": code,
                "message": message,
                "details": details,
            },
        )
        return updated

    def _new_outbox(
        self,
        change: PurchaseRequestChange,
        now: datetime,
    ) -> OutboxEntry:
        """创建 Outbox 写回条目。"""
        return OutboxEntry(
            outbox_id=f"OUT-{change.change_id.removeprefix('CHG-')}",
            change_id=change.change_id,
            idempotency_key=change.idempotency_key,
            status="pending",
            attempts=0,
            max_attempts=self._outbox_max_attempts,
            next_attempt_at=now,
            created_at=now,
            updated_at=now,
        )

    def _require_change(self, change_id: str) -> PurchaseRequestChange:
        """获取变更单；不存在时抛错。"""
        change = self._change_store.get_change(change_id)
        if change is None:
            raise ChangeNotFoundError(
                "未找到变更单",
                details=[{"change_id": change_id}],
            )
        return change

    def _resolve_actor(self, actor_id: str) -> User | None:
        """从服务端用户表解析操作者和角色。"""
        return self._user_directory.get_user(actor_id)

    def _audit(
        self,
        *,
        task_id: str,
        trace_id: str,
        event_type: str,
        actor: str,
        payload: dict[str, Any],
    ) -> None:
        """写入变更相关审计事件。"""
        self._audit_sink.record(
            AuditEvent(
                trace_id=trace_id,
                task_id=task_id,
                event_type=event_type,
                actor=actor,
                payload=payload,
            )
        )

    @staticmethod
    def _ensure_aware(value: datetime | None) -> datetime | None:
        """将日期时间统一为带时区的 UTC 值。"""
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
