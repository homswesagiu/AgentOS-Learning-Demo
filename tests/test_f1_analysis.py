from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from agentos.adapters.models import FakeModel
from agentos.adapters.persistence import SQLiteTaskStore
from agentos.adapters.tools import JSONFileProcurementTools
from agentos.errors import ModelInvocationError
from tests.base import DATA_DIR, ServiceTestCase, workspace_tempdir


class FailingInvocationModel(FakeModel):
    def complete(self, request):  # type: ignore[override]
        self.calls.append(request)
        raise ModelInvocationError("模拟模型网关不可用")


class F1AnalysisTests(ServiceTestCase):
    def test_read_only_analysis_completes_with_trace_and_audit(self) -> None:
        result = self.service.run(self.exception_payload())

        self.assertEqual("completed", result.status)
        self.assertIsNotNone(result.suggestion)
        suggestion = result.suggestion
        assert suggestion is not None
        self.assertEqual("EX-MOTOR42-001", suggestion.exception_id)
        self.assertEqual("MOTOR-42", suggestion.material_id)
        self.assertTrue(suggestion.suggestion_id.startswith("S-"))
        self.assertEqual("1", suggestion.version)
        self.assertEqual(["库存低于安全库存"], suggestion.data_quality_warnings)
        self.assertEqual([], result.errors)
        # F2: every completed suggestion must resolve to retrieved evidence.
        self.assertTrue(suggestion.evidence_ids)
        self.assertEqual(len(suggestion.evidence_ids), len(suggestion.evidence))
        self.assertEqual(
            {item.evidence_id for item in suggestion.evidence},
            set(suggestion.evidence_ids),
        )
        self.assertTrue(all(item.snippet for item in suggestion.evidence))
        # The fake result must be clearly marked as a test double.
        self.assertIn("fake_model", suggestion.risk_flags)

        # The model gateway receives only the logical application alias.
        self.assertEqual(1, len(self.model.calls))
        self.assertEqual("procurement-analysis", self.model.calls[0].model_alias)

        events = self.audit_sink.list_events(result.task_id)
        self.assertEqual(
            [
                "task_received",
                "context_loaded",
                "evidence_retrieved",
                "suggestion_generated",
                "task_completed",
            ],
            [event.event_type for event in events],
        )
        for event in events:
            self.assertEqual(result.trace_id, event.trace_id)

        spans = self.finished_spans()
        names = {span.name for span in spans}
        self.assertTrue(
            {
                "procurement_analysis",
                "validate_input",
                "gather_context",
                "tool.inventory",
                "tool.contract",
                "tool.budget",
                "retrieve_evidence",
                "evidence.search",
                "generate_suggestion",
                "model.call",
            }.issubset(names),
            names,
        )
        trace_ids = {f"{span.context.trace_id:032x}" for span in spans}
        self.assertEqual({result.trace_id}, trace_ids)

        stored = self.task_store.get(result.task_id)
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertEqual("completed", stored.status)
        self.assertIsNotNone(stored.suggestion)

    def test_tools_surface_is_read_only(self) -> None:
        self.assertEqual(("inventory", "contract", "budget"), self.tools.read_tool_names())
        public_names = {
            name
            for name in dir(self.tools)
            if not name.startswith("_") and callable(getattr(self.tools, name))
        }
        self.assertEqual(0, sum("write" in name.lower() for name in public_names))

    def test_invalid_input_fails_without_calling_model(self) -> None:
        payload = self.exception_payload()
        payload.pop("material_id")

        result = self.service.run(payload)

        self.assertEqual("failed", result.status)
        self.assertIsNone(result.suggestion)
        self.assertEqual(["INVALID_INPUT"], [error.code for error in result.errors])
        self.assertEqual(0, len(self.model.calls))
        self.assertEqual(
            ["task_received", "task_failed"],
            self.audit_event_types(result.task_id),
        )
        stored = self.task_store.get(result.task_id)
        assert stored is not None
        self.assertEqual("failed", stored.status)

    def test_missing_tool_file_fails_explicitly(self) -> None:
        with workspace_tempdir() as tmp:
            tmp_dir = Path(tmp)
            shutil.copyfile(DATA_DIR / "inventory.json", tmp_dir / "inventory.json")
            shutil.copyfile(DATA_DIR / "budgets.json", tmp_dir / "budgets.json")
            tools = JSONFileProcurementTools(tmp_dir)
            service = self.build_service(tools=tools)

            result = service.run(self.exception_payload())

        self.assertEqual("failed", result.status)
        self.assertEqual(["TOOL_UNAVAILABLE"], [error.code for error in result.errors])
        self.assertIsNone(result.suggestion)
        self.assertEqual(0, len(self.model.calls))
        self.assertEqual(
            ["task_received", "task_failed"],
            self.audit_event_types(result.task_id),
        )

    def test_invalid_model_json_fails_explicitly(self) -> None:
        model = FakeModel(content='{"exception_id": "EX-MOTOR42-001",')
        service = self.build_service(model=model)

        result = service.run(self.exception_payload())

        self.assertEqual("failed", result.status)
        self.assertIsNone(result.suggestion)
        self.assertEqual(
            ["MODEL_OUTPUT_INVALID"],
            [error.code for error in result.errors],
        )
        self.assertEqual(1, len(model.calls))
        self.assertEqual(
            [
                "task_received",
                "context_loaded",
                "evidence_retrieved",
                "task_failed",
            ],
            self.audit_event_types(result.task_id),
        )

    def test_model_identity_mismatch_fails_explicitly(self) -> None:
        model = FakeModel(
            content=json.dumps(
                {
                    "exception_id": "EX-MOTOR42-001",
                    "material_id": "WRONG-MATERIAL",
                    "recommendation": "x",
                    "rationale": "y",
                    "risk_flags": [],
                    "data_quality_warnings": [],
                },
                ensure_ascii=False,
            )
        )
        service = self.build_service(model=model)

        result = service.run(self.exception_payload())

        self.assertEqual("failed", result.status)
        self.assertEqual(
            ["MODEL_OUTPUT_INVALID"],
            [error.code for error in result.errors],
        )
        self.assertEqual(1, len(model.calls))

    def test_model_invocation_failure_is_explicit(self) -> None:
        model = FailingInvocationModel()
        service = self.build_service(model=model)

        result = service.run(self.exception_payload())

        self.assertEqual("failed", result.status)
        self.assertEqual(
            ["MODEL_INVOCATION_FAILED"],
            [error.code for error in result.errors],
        )
        self.assertEqual(1, len(model.calls))

    def test_fake_backend_is_deterministic_except_identity(self) -> None:
        first = self.service.run(self.exception_payload())
        second = self.service.run(self.exception_payload())

        assert first.suggestion is not None
        assert second.suggestion is not None
        self.assertEqual(first.status, second.status)
        self.assertEqual(first.suggestion.recommendation, second.suggestion.recommendation)
        self.assertEqual(first.suggestion.rationale, second.suggestion.rationale)
        self.assertEqual(first.suggestion.risk_flags, second.suggestion.risk_flags)
        self.assertNotEqual(first.suggestion.suggestion_id, second.suggestion.suggestion_id)
        self.assertNotEqual(first.trace_id, second.trace_id)

    def test_task_state_is_readable_from_new_store_connection(self) -> None:
        result = self.service.run(self.exception_payload())
        self.assertEqual("completed", result.status)

        new_store = SQLiteTaskStore(self.db_path)
        try:
            task = new_store.get(result.task_id)
        finally:
            new_store.close()

        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual("completed", task.status)
        self.assertEqual(result.trace_id, task.trace_id)
        self.assertIsNotNone(task.suggestion)


if __name__ == "__main__":
    unittest.main()
