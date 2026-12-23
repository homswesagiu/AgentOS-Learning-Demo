from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from agentos.api.ui_app import create_ui_app
from agentos.config import Settings
from tests.base import DATA_DIR, workspace_tempdir


class UiApiTests(unittest.TestCase):
    def setUp(self) -> None:
        tmpdir = workspace_tempdir()
        self.addCleanup(shutil.rmtree, tmpdir.path, ignore_errors=True)
        db_path = Path(tmpdir.path) / "ui.sqlite3"
        erp_path = Path(tmpdir.path) / "erp.sqlite3"
        settings = Settings(
            _env_file=None,
            model_backend="fake",
            agentos_db_path=db_path,
            agentos_data_dir=DATA_DIR,
            agentos_evidence_path=DATA_DIR / "knowledge_documents.json",
            agentos_users_path=DATA_DIR / "users.json",
            fake_erp_db_path=erp_path,
            fake_erp_requests_path=DATA_DIR / "purchase_requests.json",
            otel_console_export=False,
            otel_otlp_export=False,
            langfuse_host=None,
            langfuse_base_url=None,
            langfuse_public_key=None,
            langfuse_secret_key=None,
            langfuse_project_id=None,
        )
        self.app = create_ui_app(settings)
        self.client = TestClient(self.app)

    def _sample(self, case_id: str) -> dict:
        response = self.client.get("/api/samples")
        self.assertEqual(200, response.status_code)
        for sample in response.json():
            if sample["id"] == case_id:
                return sample
        raise AssertionError(f"sample not found: {case_id}")

    def _run_sample(self, case_id: str, *, include_content: bool = True) -> dict:
        sample = self._sample(case_id)
        response = self.client.post(
            "/api/analysis-runs",
            json={
                "exception": sample["exception"],
                "roles": sample["roles"],
                "model_backend": "fake",
                "include_content": include_content,
            },
        )
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def test_index_and_samples_are_available(self) -> None:
        index = self.client.get("/")
        self.assertEqual(200, index.status_code)
        self.assertIn("AgentOS Run Lab", index.text)
        self.assertEqual(200, self.client.get("/static/app.js").status_code)
        self.assertEqual(200, self.client.get("/static/styles.css").status_code)

        response = self.client.get("/api/samples")
        self.assertEqual(200, response.status_code)
        sample_ids = [item["id"] for item in response.json()]
        self.assertEqual(["AN-001", "AN-002", "AN-006", "SEC-001"], sample_ids)

    def test_live_analysis_returns_full_timeline_and_artifacts(self) -> None:
        view = self._run_sample("AN-001")
        self.assertEqual("completed", view["status"])
        self.assertEqual("run_events", view["timeline_source"])

        steps = {step["step"]: step for step in view["steps"]}
        self.assertEqual(
            [
                "task_received",
                "validate_input",
                "gather_context",
                "retrieve_evidence",
                "model_requested",
                "model_responded",
                "suggestion_validated",
                "task_finalized",
            ],
            [step["step"] for step in view["steps"]],
        )
        self.assertTrue(all(step["status"] == "completed" for step in steps.values()))
        self.assertEqual("models.py::ModelGateway.complete", steps["model_responded"]["function"])
        self.assertEqual("completed", steps["task_finalized"]["status"])

        artifacts = view["artifacts"]
        self.assertEqual("EX-MOTOR42-001", artifacts["validated_exception"]["exception_id"])
        self.assertEqual("MOTOR-42", artifacts["inventory"]["material_id"])
        self.assertIsNotNone(artifacts["evidence"])
        self.assertIsNotNone(artifacts["model_request"])
        self.assertIsNotNone(artifacts["model_response"])
        self.assertEqual("MOTOR-42", artifacts["suggestion"]["material_id"])

        task_id = view["task_id"]
        restored = self.client.get(f"/api/analysis-runs/{task_id}")
        self.assertEqual(200, restored.status_code)
        restored_view = restored.json()
        self.assertEqual("audit_events", restored_view["timeline_source"])
        self.assertEqual("completed", restored_view["status"])
        self.assertTrue(
            any(step["step"] == "validate_input" and step["status"] == "unknown"
                for step in restored_view["steps"])
        )

    def test_guest_evidence_failure_stops_before_model(self) -> None:
        view = self._run_sample("AN-006")
        self.assertEqual("failed", view["status"])
        steps = {step["step"]: step for step in view["steps"]}
        self.assertEqual("completed", steps["validate_input"]["status"])
        self.assertEqual("completed", steps["gather_context"]["status"])
        self.assertEqual("failed", steps["retrieve_evidence"]["status"])
        self.assertEqual("skipped", steps["model_requested"]["status"])
        self.assertEqual("skipped", steps["model_responded"]["status"])
        self.assertEqual("failed", steps["task_finalized"]["status"])
        failed_event = next(
            event
            for event in view["artifacts"]["audit_events"]
            if event["event_type"] == "task_failed"
        )
        self.assertEqual("EVIDENCE_NOT_FOUND", failed_event["payload"]["error_codes"][0])

    def test_invalid_input_shows_validation_failure(self) -> None:
        view = self._run_sample("AN-002")
        self.assertEqual("failed", view["status"])
        steps = {step["step"]: step for step in view["steps"]}
        self.assertEqual("failed", steps["validate_input"]["status"])
        self.assertEqual("skipped", steps["gather_context"]["status"])
        self.assertEqual("skipped", steps["model_requested"]["status"])

    def test_content_can_be_hidden(self) -> None:
        view = self._run_sample("AN-001", include_content=False)
        self.assertEqual("completed", view["status"])
        self.assertIsNone(view["artifacts"]["model_request"])
        self.assertIsNone(view["artifacts"]["model_response"])
        self.assertIsNotNone(view["artifacts"]["suggestion"])

    def test_natural_language_endpoints_require_higress(self) -> None:
        extraction = self.client.post(
            "/api/input-extractions",
            json={"text": "MOTOR-42 需要采购 120 件", "model_backend": "fake"},
        )
        self.assertEqual(400, extraction.status_code)
        self.assertIn("Higress", extraction.text)

        view = self._run_sample("AN-001")
        narrative = self.client.post(
            f"/api/analysis-runs/{view['task_id']}/narrative",
            json={"model_backend": "fake"},
        )
        self.assertEqual(400, narrative.status_code)
        self.assertIn("FakeModel", narrative.text)


if __name__ == "__main__":
    unittest.main()
