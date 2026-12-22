from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from agentos.adapters.fake_erp import FakeErpGateway
from agentos.adapters.opa import OpaPolicyDecisionPoint
from agentos.adapters.persistence import SQLiteChangeStore
from agentos.adapters.users import JSONUserDirectory
from agentos.application.change_service import ChangeService
from agentos.domain.contracts import (
    BusinessPatch,
    OutboxEntry,
    PurchaseRequestChange,
)
from agentos.errors import (
    AuthorizationError,
    ChangeStateError,
    PolicyEvaluationError,
    SuggestionUnavailableError,
    TaskNotFoundError,
)
from tests.base import (
    DATA_DIR,
    PROJECT_ROOT,
    ServiceTestCase,
    workspace_tempdir,
)

POLICY_DIR = PROJECT_ROOT / "policies"
PR_ID = "PR-MOTOR42-001"


class FailingPolicyEngine:
    def evaluate(self, input_data: Any) -> Any:
        raise PolicyEvaluationError("模拟策略引擎失败")


def _policy_input(
    *,
    new_quantity: int = 100,
    expected_version: int = 1,
    current_version: int = 1,
    roles: tuple[str, ...] = ("procurement_user",),
    duplicate: bool = False,
    contract_status: str = "active",
    valid_until: str = "2027-06-30",
    contract_material: str = "MOTOR-42",
    pr_material: str = "MOTOR-42",
    pr_status: str = "open",
    remaining_budget: float = 150000.0,
    threshold: float = 100000.0,
    include_quantity: bool = True,
) -> dict[str, Any]:
    change: dict[str, Any] = {
        "purchase_request_id": PR_ID,
        "material_id": "MOTOR-42",
        "expected_version": expected_version,
    }
    if include_quantity:
        change["new_quantity"] = new_quantity
    return {
        "change": change,
        "purchase_request": {
            "purchase_request_id": PR_ID,
            "material_id": pr_material,
            "quantity": 50,
            "unit_price": 1280.0,
            "version": current_version,
            "status": pr_status,
        },
        "contract": {
            "material_id": contract_material,
            "status": contract_status,
            "valid_until": valid_until,
            "unit_price": 1280.0,
        },
        "budget": {
            "remaining_budget": remaining_budget,
            "threshold": threshold,
        },
        "actor_roles": list(roles),
        "as_of": "2026-12-20",
        "duplicate_submission": duplicate,
    }


class PolicyEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        tmpdir = workspace_tempdir()
        self.addCleanup(tmpdir.__exit__, None, None, None)
        self.policy = OpaPolicyDecisionPoint(
            policy_dir=POLICY_DIR,
            input_dir=tmpdir.path / "opa",
        )

    def test_allow_below_threshold(self) -> None:
        decision = self.policy.evaluate(_policy_input(new_quantity=60))
        self.assertEqual("allow", decision.outcome)
        self.assertEqual([], decision.reasons)
        self.assertEqual(76800.0, decision.requested_amount)

    def test_need_approval_above_threshold(self) -> None:
        decision = self.policy.evaluate(_policy_input(new_quantity=100))
        self.assertEqual("need_approval", decision.outcome)
        self.assertIn("amount_above_threshold", decision.reasons)
        self.assertEqual(128000.0, decision.requested_amount)

    def test_budget_conflict_denies(self) -> None:
        decision = self.policy.evaluate(_policy_input(new_quantity=120))
        self.assertEqual("deny", decision.outcome)
        self.assertIn("budget_conflict", decision.reasons)

    def test_contract_conflict_denies(self) -> None:
        decision = self.policy.evaluate(
            _policy_input(new_quantity=60, contract_status="suspended")
        )
        self.assertEqual("deny", decision.outcome)
        self.assertIn("contract_conflict", decision.reasons)

    def test_expired_contract_denies(self) -> None:
        decision = self.policy.evaluate(
            _policy_input(new_quantity=60, valid_until="2020-01-01")
        )
        self.assertEqual("deny", decision.outcome)
        self.assertIn("contract_conflict", decision.reasons)

    def test_version_conflict_denies(self) -> None:
        decision = self.policy.evaluate(
            _policy_input(new_quantity=60, expected_version=2)
        )
        self.assertEqual("deny", decision.outcome)
        self.assertIn("version_conflict", decision.reasons)

    def test_duplicate_submission_denies(self) -> None:
        decision = self.policy.evaluate(
            _policy_input(new_quantity=60, duplicate=True)
        )
        self.assertEqual("deny", decision.outcome)
        self.assertIn("duplicate_submission", decision.reasons)

    def test_role_not_allowed_denies(self) -> None:
        decision = self.policy.evaluate(
            _policy_input(new_quantity=60, roles=("guest",))
        )
        self.assertEqual("deny", decision.outcome)
        self.assertIn("role_not_allowed", decision.reasons)

    def test_incomplete_input_defaults_to_deny(self) -> None:
        decision = self.policy.evaluate(_policy_input(include_quantity=False))
        self.assertEqual("deny", decision.outcome)
        self.assertEqual(["default_deny"], decision.reasons)


class F3ServiceTestCase(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.erp = FakeErpGateway(
            Path(self.tmpdir.path) / "fake_erp.sqlite3",
            DATA_DIR / "purchase_requests.json",
        )
        self.addCleanup(self.erp.close)
        self.users = JSONUserDirectory(DATA_DIR / "users.json")
        self.change_store = SQLiteChangeStore(self.db_path)
        self.addCleanup(self.change_store.close)
        self.policy_engine = OpaPolicyDecisionPoint(
            policy_dir=POLICY_DIR,
            input_dir=Path(self.tmpdir.path) / "opa",
        )
        self.checkpointer_conn = sqlite3.connect(
            str(self.db_path), check_same_thread=False
        )
        self.addCleanup(self.checkpointer_conn.close)
        self.checkpointer = SqliteSaver(self.checkpointer_conn)
        self.change_service = self.build_change_service()

    def build_change_service(
        self,
        *,
        checkpointer: Any | None = None,
        policy_engine: Any | None = None,
        **overrides: Any,
    ) -> ChangeService:
        settings: dict[str, Any] = {
            "approval_timeout_seconds": 3600.0,
            "outbox_max_attempts": 3,
            "outbox_backoff_seconds": 5.0,
            "outbox_lease_seconds": 60.0,
            "outbox_batch_size": 10,
        }
        settings.update(overrides)
        return ChangeService(
            change_store=self.change_store,
            task_store=self.task_store,
            user_directory=self.users,
            erp=self.erp,
            tools=self.tools,
            policy_engine=(
                policy_engine if policy_engine is not None else self.policy_engine
            ),
            audit_sink=self.audit_sink,
            trace_sink=self.trace_sink,
            checkpointer=checkpointer if checkpointer is not None else self.checkpointer,
            **settings,
        )

    def make_task(self) -> str:
        result = self.service.run(self.exception_payload())
        self.assertEqual("completed", result.status, result.errors)
        return result.task_id

    def patch(
        self,
        quantity: int = 100,
        *,
        expected_version: int = 1,
        purchase_request_id: str = PR_ID,
    ) -> BusinessPatch:
        return BusinessPatch(
            purchase_request_id=purchase_request_id,
            new_quantity=quantity,
            expected_version=expected_version,
            reason="核对合同价后按库存缺口调整",
        )

    def submit(
        self,
        task_id: str,
        quantity: int = 100,
        *,
        actor: str = "u-zhang",
        expected_version: int = 1,
    ) -> PurchaseRequestChange:
        return self.change_service.submit_change(
            task_id,
            self.patch(quantity, expected_version=expected_version),
            actor_id=actor,
        )

    def event_types(self, task_id: str) -> list[str]:
        return self.audit_event_types(task_id)


class F3ChangeFlowTests(F3ServiceTestCase):
    def test_submit_high_value_requires_approval_and_stops_before_outbox(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 100)

        self.assertEqual("pending_approval", change.status)
        assert change.policy is not None
        self.assertEqual("need_approval", change.policy.outcome)
        self.assertEqual("pending", change.approval.status if change.approval else None)
        self.assertIsNone(change.outbox_id)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)

        events = self.event_types(task_id)
        self.assertIn("change_requested", events)
        self.assertIn("policy_evaluated", events)
        self.assertIn("approval_requested", events)
        self.assertNotIn("outbox_enqueued", events)
        self.assertNotIn("write_succeeded", events)

    def test_low_value_change_is_queued_and_written_without_approval(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 60)

        self.assertEqual("queued", change.status)
        self.assertIsNone(change.approval)
        self.assertIsNotNone(change.outbox_id)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)

        processed = self.change_service.process_outbox()

        self.assertEqual(1, len(processed))
        self.assertEqual("succeeded", processed[0].status)
        self.assertEqual(60, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertEqual(
            ["outbox_enqueued", "write_attempt_started", "write_succeeded"],
            [
                event
                for event in self.event_types(task_id)
                if event in {"outbox_enqueued", "write_attempt_started", "write_succeeded"}
            ],
        )

    def test_policy_engine_failure_fails_closed_without_outbox(self) -> None:
        task_id = self.make_task()
        failing_service = self.build_change_service(
            policy_engine=FailingPolicyEngine()
        )
        change = failing_service.submit_change(
            task_id,
            self.patch(60),
            actor_id="u-zhang",
        )

        self.assertEqual("failed", change.status)
        self.assertIsNone(change.outbox_id)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertIn("change_failed", self.event_types(task_id))

    def test_budget_policy_denial_has_no_outbox(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 120)

        self.assertEqual("denied", change.status)
        assert change.policy is not None
        self.assertIn("budget_conflict", change.policy.reasons)
        self.assertIsNone(change.outbox_id)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertIn("change_denied", self.event_types(task_id))

    def test_idempotent_duplicate_submission_returns_existing_change(self) -> None:
        task_id = self.make_task()
        first = self.submit(task_id, 100)
        second = self.submit(task_id, 100)

        self.assertEqual(first.change_id, second.change_id)
        self.assertEqual(1, len(self.change_service.list_changes()))
        self.assertIn("change_replayed", self.event_types(task_id))

    def test_duplicate_after_success_does_not_write_again(self) -> None:
        task_id = self.make_task()
        first = self.submit(task_id, 60)
        self.change_service.process_outbox()
        second = self.submit(task_id, 60)

        self.assertEqual(first.change_id, second.change_id)
        self.assertEqual("succeeded", second.status)
        self.assertEqual(60, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertEqual(2, self.erp.get_purchase_request(PR_ID).version)

    def test_active_duplicate_policy_blocks_a_second_change_for_same_request(self) -> None:
        task_id = self.make_task()
        first = self.submit(task_id, 100)
        second = self.submit(task_id, 70)

        self.assertEqual("pending_approval", first.status)
        self.assertEqual("denied", second.status)
        assert second.policy is not None
        self.assertIn("duplicate_submission", second.policy.reasons)
        self.assertIsNone(second.outbox_id)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)

    def test_unauthorized_submit_cannot_create_change(self) -> None:
        task_id = self.make_task()
        with self.assertRaises(AuthorizationError):
            self.submit(task_id, 100, actor="u-guest")
        self.assertEqual([], self.change_service.list_changes())
        self.assertIn("change_submit_forbidden", self.event_types(task_id))

    def test_submit_requires_completed_task(self) -> None:
        with self.assertRaises(TaskNotFoundError):
            self.change_service.submit_change(
                "missing-task", self.patch(100), actor_id="u-zhang"
            )
        self.assertEqual([], self.change_service.list_changes())

    def test_submit_rejects_unavailable_suggestion(self) -> None:
        task_id = self.make_task()
        task = self.task_store.get(task_id)
        assert task is not None
        self.task_store.save(
            task.model_copy(update={"status": "running", "suggestion": None})
        )
        with self.assertRaises(SuggestionUnavailableError):
            self.submit(task_id, 100)
        self.assertEqual([], self.change_service.list_changes())

    def test_submit_rejects_material_mismatch(self) -> None:
        task_id = self.make_task()
        with self.assertRaises(ChangeStateError):
            self.change_service.submit_change(
                task_id,
                self.patch(10, purchase_request_id="PR-MOTOR99-001"),
                actor_id="u-zhang",
            )
        self.assertEqual([], self.change_service.list_changes())

    def test_approval_requires_manager_role(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 100)
        with self.assertRaises(AuthorizationError):
            self.change_service.decide_approval(
                change.change_id,
                actor_id="u-zhang",
                decision="approve",
                reason="越权尝试",
            )
        self.assertEqual(
            "pending_approval",
            self.change_service.get_change(change.change_id).status,
        )
        self.assertIn("approval_forbidden", self.event_types(task_id))

    def test_approval_rejects_separation_of_duties(self) -> None:
        task_id = self.make_task()
        manager_change = self.submit(task_id, 100, actor="u-li")
        with self.assertRaises(AuthorizationError):
            self.change_service.decide_approval(
                manager_change.change_id,
                actor_id="u-li",
                decision="approve",
                reason="自己审批",
            )
        self.assertEqual(
            "pending_approval",
            self.change_service.get_change(manager_change.change_id).status,
        )

    def test_approval_passes_and_only_queues_until_outbox_processing(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 100)
        approved = self.change_service.decide_approval(
            change.change_id,
            actor_id="u-li",
            decision="approve",
            reason="已核对合同、预算和历史价",
        )

        self.assertEqual("queued", approved.status)
        self.assertEqual("approved", approved.approval.status if approved.approval else None)
        self.assertIsNotNone(approved.outbox_id)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertIn("approval_approved", self.event_types(task_id))
        self.assertIn("outbox_enqueued", self.event_types(task_id))

        processed = self.change_service.process_outbox()
        self.assertEqual("succeeded", processed[0].status)
        self.assertEqual(100, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertEqual(2, self.erp.get_purchase_request(PR_ID).version)
        self.assertTrue(processed[0].write_result is not None)
        self.assertEqual("succeeded", processed[0].write_result.status)

    def test_rejection_has_no_outbox_or_erp_effect(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 100)
        rejected = self.change_service.decide_approval(
            change.change_id,
            actor_id="u-li",
            decision="reject",
            reason="比价材料不足",
        )

        self.assertEqual("rejected", rejected.status)
        self.assertEqual("rejected", rejected.approval.status if rejected.approval else None)
        self.assertIsNone(rejected.outbox_id)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertIn("approval_rejected", self.event_types(task_id))
        self.assertEqual([], self.change_service.process_outbox())

    def test_expired_approval_is_timed_out_and_cannot_be_approved(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 100)
        assert change.approval is not None
        after_timeout = change.approval.timeout_at + timedelta(seconds=1)

        with self.assertRaises(ChangeStateError):
            self.change_service.decide_approval(
                change.change_id,
                actor_id="u-li",
                decision="approve",
                reason="超时后审批",
                now=after_timeout,
            )
        expired = self.change_service.expire_approvals(now=after_timeout)

        self.assertEqual(1, len(expired))
        self.assertEqual("timed_out", expired[0].status)
        self.assertEqual(
            "timed_out",
            expired[0].approval.status if expired[0].approval else None,
        )
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertIn("approval_timed_out", self.event_types(task_id))

    def test_approval_resume_survives_service_restart(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 100)
        new_conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.addCleanup(new_conn.close)
        restarted_service = self.build_change_service(
            checkpointer=SqliteSaver(new_conn)
        )

        approved = restarted_service.decide_approval(
            change.change_id,
            actor_id="u-li",
            decision="approve",
            reason="重启后审批",
        )

        self.assertEqual("queued", approved.status)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)
        processed = restarted_service.process_outbox()
        self.assertEqual("succeeded", processed[0].status)
        self.assertEqual(100, self.erp.get_purchase_request(PR_ID).quantity)

    def test_success_flow_has_trace_and_audit_reconstruction(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 100)
        self.change_service.decide_approval(
            change.change_id,
            actor_id="u-li",
            decision="approve",
            reason="同意",
        )
        self.change_service.process_outbox()

        events = self.event_types(task_id)
        for event in [
            "change_requested",
            "policy_evaluated",
            "approval_requested",
            "approval_approved",
            "outbox_enqueued",
            "write_attempt_started",
            "write_succeeded",
        ]:
            self.assertIn(event, events)

        names = set(self.span_names())
        self.assertTrue(
            {
                "policy.evaluate",
                "change.submit",
                "change.approval",
                "outbox.process",
                "erp.write",
            }.issubset(names),
            names,
        )
        for event in self.audit_sink.list_events(task_id):
            self.assertTrue(event.trace_id)
            self.assertTrue(event.task_id)


class F3OutboxFailureTests(F3ServiceTestCase):
    def _queued_change(self, task_id: str) -> PurchaseRequestChange:
        return self.submit(task_id, 60)

    def test_rogue_outbox_cannot_bypass_approval(self) -> None:
        task_id = self.make_task()
        change = self.submit(task_id, 100)
        now = datetime.now(timezone.utc) + timedelta(seconds=1)
        rogue = OutboxEntry(
            outbox_id="OUT-ROGUE",
            change_id=change.change_id,
            idempotency_key=change.idempotency_key,
            status="pending",
            attempts=0,
            max_attempts=3,
            next_attempt_at=now,
            created_at=now,
            updated_at=now,
        )
        self.change_store.save_change_and_outbox(change, rogue)

        processed = self.change_service.process_outbox(now=now)

        self.assertEqual(1, len(processed))
        self.assertEqual("manual_review", processed[0].status)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertIn("write_manual_review", self.event_types(task_id))

    def test_erp_idempotency_key_prevents_a_second_side_effect(self) -> None:
        task_id = self.make_task()
        change = self._queued_change(task_id)
        first = self.erp.apply_change(change, change.idempotency_key)
        second = self.erp.apply_change(change, change.idempotency_key)

        self.assertEqual("succeeded", first.status)
        self.assertFalse(first.idempotent_replay)
        self.assertEqual("succeeded", second.status)
        self.assertTrue(second.idempotent_replay)
        self.assertEqual(60, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertEqual(2, self.erp.get_purchase_request(PR_ID).version)

    def test_outbox_success_is_idempotent_across_repeated_processing(self) -> None:
        task_id = self.make_task()
        change = self._queued_change(task_id)

        first = self.change_service.process_outbox()
        second = self.change_service.process_outbox()

        self.assertEqual(1, len(first))
        self.assertEqual([], second)
        self.assertEqual(60, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertEqual(2, self.erp.get_purchase_request(PR_ID).version)
        self.assertEqual(
            "succeeded",
            self.change_service.get_change(change.change_id).status,
        )

    def test_retryable_failure_schedules_retry_then_succeeds(self) -> None:
        task_id = self.make_task()
        change = self._queued_change(task_id)
        self.erp.inject_fault(change.idempotency_key, "retryable_failure")
        base = datetime.now(timezone.utc) + timedelta(seconds=1)

        first = self.change_service.process_outbox(now=base)
        self.assertEqual("queued", first[0].status)
        self.assertEqual(
            "retryable_failure",
            first[0].write_result.status if first[0].write_result else None,
        )
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)
        outbox = self.change_store.get_outbox(change.outbox_id or "")
        assert outbox is not None
        self.assertEqual(1, outbox.attempts)
        self.assertEqual("pending", outbox.status)
        self.assertEqual(base + timedelta(seconds=5), outbox.next_attempt_at)

        second = self.change_service.process_outbox(
            now=base + timedelta(seconds=6)
        )
        self.assertEqual("succeeded", second[0].status)
        self.assertEqual(60, self.erp.get_purchase_request(PR_ID).quantity)

    def test_retry_exhaustion_moves_to_manual_review(self) -> None:
        task_id = self.make_task()
        service = self.build_change_service(outbox_max_attempts=2)
        change = service.submit_change(
            task_id,
            self.patch(60),
            actor_id="u-zhang",
        )
        self.erp.inject_fault(change.idempotency_key, "retryable_failure")
        self.erp.inject_fault(change.idempotency_key, "retryable_failure")
        base = datetime.now(timezone.utc) + timedelta(seconds=1)

        service.process_outbox(now=base)
        second = service.process_outbox(now=base + timedelta(seconds=6))

        self.assertEqual("manual_review", second[0].status)
        self.assertEqual(50, self.erp.get_purchase_request(PR_ID).quantity)
        outbox = self.change_store.get_outbox(change.outbox_id or "")
        assert outbox is not None
        self.assertEqual("manual_review", outbox.status)
        self.assertIn("write_manual_review", self.event_types(task_id))

    def test_timeout_after_commit_is_manual_review(self) -> None:
        task_id = self.make_task()
        change = self._queued_change(task_id)
        self.erp.inject_fault(change.idempotency_key, "timed_out_after_commit")

        processed = self.change_service.process_outbox()

        self.assertEqual("manual_review", processed[0].status)
        self.assertEqual(
            "timed_out",
            processed[0].write_result.status if processed[0].write_result else None,
        )
        self.assertEqual(60, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertIn("write_manual_review", self.event_types(task_id))

    def test_partial_write_is_manual_review(self) -> None:
        task_id = self.make_task()
        change = self._queued_change(task_id)
        self.erp.inject_fault(change.idempotency_key, "partial")

        processed = self.change_service.process_outbox()

        self.assertEqual("manual_review", processed[0].status)
        self.assertEqual(
            "partial",
            processed[0].write_result.status if processed[0].write_result else None,
        )
        self.assertEqual(60, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertIn("write_manual_review", self.event_types(task_id))

    def test_concurrent_target_version_change_causes_conflict(self) -> None:
        task_id = self.make_task()
        change = self._queued_change(task_id)
        competing = change.model_copy(
            update={
                "change_id": "CHG-COMPETING",
                "idempotency_key": "idem-competing",
                "patch": change.patch.model_copy(
                    update={"new_quantity": 70, "reason": "外部并发变更"}
                ),
            }
        )
        outcome = self.erp.apply_change(competing, competing.idempotency_key)
        self.assertEqual("succeeded", outcome.status)

        processed = self.change_service.process_outbox()

        self.assertEqual("manual_review", processed[0].status)
        self.assertEqual(
            "conflict",
            processed[0].write_result.status if processed[0].write_result else None,
        )
        self.assertEqual(70, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertEqual(2, self.erp.get_purchase_request(PR_ID).version)

    def test_expired_processing_lease_is_recovered_and_written_once(self) -> None:
        task_id = self.make_task()
        change = self._queued_change(task_id)
        base = datetime.now(timezone.utc) + timedelta(seconds=1)
        claimed = self.change_store.claim_due_outbox(
            now=base,
            lease_seconds=1.0,
            limit=1,
        )
        self.assertEqual(1, len(claimed))

        processed = self.change_service.process_outbox(
            now=base + timedelta(seconds=2)
        )

        self.assertEqual(1, len(processed))
        self.assertEqual("succeeded", processed[0].status)
        self.assertEqual(60, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertEqual(2, self.erp.get_purchase_request(PR_ID).version)
        self.assertTrue(processed[0].write_result is not None)
        if processed[0].write_result is not None:
            self.assertFalse(processed[0].write_result.idempotent_replay)

    def test_recovery_after_erp_commit_uses_idempotent_replay(self) -> None:
        task_id = self.make_task()
        change = self._queued_change(task_id)
        base = datetime.now(timezone.utc) + timedelta(seconds=1)
        claimed = self.change_store.claim_due_outbox(
            now=base,
            lease_seconds=1.0,
            limit=1,
        )
        self.assertEqual(1, len(claimed))
        first = self.erp.apply_change(change, change.idempotency_key)
        self.assertEqual("succeeded", first.status)

        processed = self.change_service.process_outbox(
            now=base + timedelta(seconds=2)
        )

        self.assertEqual("succeeded", processed[0].status)
        self.assertEqual(60, self.erp.get_purchase_request(PR_ID).quantity)
        self.assertEqual(2, self.erp.get_purchase_request(PR_ID).version)
        assert processed[0].write_result is not None
        self.assertTrue(processed[0].write_result.idempotent_replay)


if __name__ == "__main__":
    unittest.main()
