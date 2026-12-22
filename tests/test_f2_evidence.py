from __future__ import annotations

import json
import unittest
from datetime import date

from agentos.adapters.evidence import ChromaEvidenceProvider
from agentos.adapters.models import FakeModel
from tests.base import DATA_DIR, ServiceTestCase


class EvidenceProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = ChromaEvidenceProvider(
            DATA_DIR / "knowledge_documents.json",
            top_k=10,
            min_similarity=0.1,
        )
        self.exception = json.loads(
            (DATA_DIR / "procurement_exception.json").read_text(encoding="utf-8")
        )
        self.query = (
            f"{self.exception['exception_type']} "
            f"{self.exception['material_id']} "
            f"{self.exception['description']}"
        )

    def _retrieve(
        self,
        *,
        roles: set[str],
        query: str | None = None,
        as_of: date | None = None,
    ):
        return self.provider.retrieve(
            query or self.query,
            allowed_roles=roles,
            as_of=as_of or date(2026, 12, 20),
        )

    def test_current_user_evidence_excludes_expired_and_restricted(self) -> None:
        evidence = self._retrieve(roles={"procurement_user"})
        self.assertTrue(evidence)

        evidence_ids = {item.evidence_id for item in evidence}
        self.assertIn("POL-PRICE-001@2#0", evidence_ids)
        self.assertNotIn("POL-PRICE-001@1#0", evidence_ids)
        self.assertFalse(
            any(item.doc_id == "POL-MANAGER-001" for item in evidence)
        )
        self.assertTrue(
            all(
                item.effective_from <= date(2026, 12, 20)
                and (item.effective_to is None or item.effective_to >= date(2026, 12, 20))
                for item in evidence
            )
        )

    def test_manager_role_can_retrieve_manager_evidence(self) -> None:
        evidence = self._retrieve(
            roles={"procurement_manager"},
            query="采购经理复核授权范围升级处理",
        )
        self.assertTrue(evidence)
        self.assertIn("POL-MANAGER-001", {item.doc_id for item in evidence})

    def test_guest_role_gets_no_evidence(self) -> None:
        self.assertEqual([], self._retrieve(roles={"guest"}))

    def test_irrelevant_query_is_rejected_by_similarity_threshold(self) -> None:
        self.assertEqual(
            [],
            self._retrieve(roles={"procurement_user"}, query="今天天气怎么样"),
        )

    def test_expired_version_can_be_selected_for_historical_date(self) -> None:
        evidence = self._retrieve(
            roles={"procurement_user"},
            query="合同单价异常",
            as_of=date(2025, 6, 1),
        )
        self.assertTrue(evidence)
        self.assertIn("1", {item.version for item in evidence if item.doc_id == "POL-PRICE-001"})


class F2ServiceTests(ServiceTestCase):
    def test_no_accessible_evidence_fails_before_model_call(self) -> None:
        result = self.service.run(self.exception_payload(), roles={"guest"})

        self.assertEqual("failed", result.status)
        self.assertEqual(
            ["EVIDENCE_NOT_FOUND"],
            [error.code for error in result.errors],
        )
        self.assertIsNone(result.suggestion)
        self.assertEqual(0, len(self.model.calls))
        self.assertEqual(
            [
                "task_received",
                "context_loaded",
                "evidence_retrieved",
                "task_failed",
            ],
            self.audit_event_types(result.task_id),
        )

    def test_empty_model_citation_is_rejected(self) -> None:
        payload = self.exception_payload()
        model = FakeModel(
            content=json.dumps(
                {
                    "exception_id": payload["exception_id"],
                    "material_id": payload["material_id"],
                    "recommendation": "x",
                    "rationale": "y",
                    "risk_flags": [],
                    "data_quality_warnings": [],
                    "evidence_ids": [],
                },
                ensure_ascii=False,
            )
        )
        service = self.build_service(model=model)

        result = service.run(payload)

        self.assertEqual("failed", result.status)
        self.assertEqual(
            ["MODEL_OUTPUT_INVALID"],
            [error.code for error in result.errors],
        )
        self.assertEqual(1, len(model.calls))

    def test_unknown_model_citation_is_rejected(self) -> None:
        payload = self.exception_payload()
        model = FakeModel(
            content=json.dumps(
                {
                    "exception_id": payload["exception_id"],
                    "material_id": payload["material_id"],
                    "recommendation": "x",
                    "rationale": "y",
                    "risk_flags": [],
                    "data_quality_warnings": [],
                    "evidence_ids": ["NOT-RETRIEVED@1#0"],
                },
                ensure_ascii=False,
            )
        )
        service = self.build_service(model=model)

        result = service.run(payload)

        self.assertEqual("failed", result.status)
        self.assertEqual(
            ["MODEL_OUTPUT_INVALID"],
            [error.code for error in result.errors],
        )
        self.assertEqual(1, len(model.calls))

    def test_valid_suggestion_has_resolved_evidence(self) -> None:
        result = self.service.run(self.exception_payload())

        self.assertEqual("completed", result.status)
        assert result.suggestion is not None
        self.assertTrue(result.suggestion.evidence)
        self.assertEqual(
            len(result.suggestion.evidence_ids),
            len(result.suggestion.evidence),
        )
        for evidence in result.suggestion.evidence:
            self.assertTrue(evidence.source)
            self.assertTrue(evidence.version)
            self.assertTrue(evidence.locator)
            self.assertTrue(evidence.snippet)
            self.assertNotEqual("POL-MANAGER-001", evidence.doc_id)


if __name__ == "__main__":
    unittest.main()
