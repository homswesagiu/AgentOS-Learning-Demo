from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone

from agentos.application.input_extraction import InputExtractionService
from agentos.application.narration import NarrationService
from agentos.domain.contracts import PurchaseSuggestion, TaskRecord
from agentos.errors import ModelOutputValidationError, SuggestionUnavailableError
from agentos.ports import ModelRequest, ModelResponse


class StubModel:
    def __init__(self, content: str) -> None:
        self.content = content
        self.requests: list[ModelRequest] = []

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        return ModelResponse(
            content=self.content,
            model="stub-model",
            usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        )


def _task(suggestion: PurchaseSuggestion | None) -> TaskRecord:
    now = datetime.now(timezone.utc)
    return TaskRecord(
        task_id="task-ui-test",
        trace_id="trace-ui-test",
        status="completed" if suggestion is not None else "failed",
        input_payload={},
        suggestion=suggestion,
        created_at=now,
        updated_at=now,
    )


class InputExtractionServiceTests(unittest.TestCase):
    def test_extract_fields_and_preserve_original_text(self) -> None:
        model = StubModel(
            json.dumps(
                {
                    "material_id": "MOTOR-42",
                    "exception_type": "purchase_price_anomaly",
                    "quantity": 120,
                    "requested_by": "张工",
                    "occurred_at": "2026-12-20T09:30:00+08:00",
                    "description": "模型改写后的描述",
                    "missing_fields": ["should_be_recomputed"],
                    "clarifying_questions": ["请确认供应商。"],
                },
                ensure_ascii=False,
            )
        )
        result = InputExtractionService(
            model=model,
            model_alias="procurement-analysis",
        ).extract("张工反馈 MOTOR-42 需要采购 120 件。")
        self.assertEqual("MOTOR-42", result.draft.material_id)
        self.assertEqual("张工", result.draft.requested_by)
        self.assertTrue(result.exception_id.startswith("EX-NL-"))
        self.assertEqual("张工反馈 MOTOR-42 需要采购 120 件。", result.draft.description)
        self.assertEqual([], result.missing_fields)
        self.assertEqual(["请确认供应商。"], result.clarifying_questions)
        request = model.requests[0]
        self.assertEqual("procurement-analysis", request.model_alias)
        self.assertEqual("input_extraction", request.metadata["purpose"])

    def test_missing_fields_are_visible_to_ui(self) -> None:
        model = StubModel(
            json.dumps(
                {
                    "material_id": "MOTOR-42",
                    "exception_type": "purchase_price_anomaly",
                    "description": "ignored",
                },
                ensure_ascii=False,
            )
        )
        result = InputExtractionService(
            model=model,
            model_alias="procurement-analysis",
        ).extract("MOTOR-42 的合同价格需要核对。")
        self.assertEqual(["quantity", "requested_by", "occurred_at"], result.missing_fields)
        self.assertEqual(3, len(result.clarifying_questions))

    def test_invalid_model_json_is_explicit(self) -> None:
        model = StubModel("not json")
        with self.assertRaises(ModelOutputValidationError):
            InputExtractionService(
                model=model,
                model_alias="procurement-analysis",
            ).extract("任意文本")

    def test_fenced_json_is_accepted(self) -> None:
        model = StubModel(
            "```json\n"
            '{"material_id":"MOTOR-42","exception_type":"purchase_price_anomaly",'
            '"quantity":120,"requested_by":"张工","occurred_at":"2026-12-20T09:30:00+08:00"}'
            "\n```"
        )
        result = InputExtractionService(
            model=model,
            model_alias="procurement-analysis",
        ).extract("原文")
        self.assertEqual([], result.missing_fields)


class NarrationServiceTests(unittest.TestCase):
    def test_render_uses_only_structured_task(self) -> None:
        suggestion = PurchaseSuggestion(
            exception_id="EX-MOTOR42-001",
            material_id="MOTOR-42",
            recommendation="暂缓并核对合同价",
            rationale="证据不足",
            risk_flags=["price_anomaly"],
            data_quality_warnings=[],
            evidence_ids=["ev-1"],
            suggestion_id="SUG-1",
            version="1",
            evidence=[],
        )
        model = StubModel("建议暂缓本次采购，并先核对合同价格。")
        result = NarrationService(
            model=model,
            model_alias="procurement-analysis",
        ).render(_task(suggestion))
        self.assertEqual("建议暂缓本次采购，并先核对合同价格。", result.narrative)
        request = model.requests[0]
        payload = json.loads(request.messages[1].content)
        self.assertEqual("MOTOR-42", payload["suggestion"]["material_id"])
        self.assertEqual("output_narration", request.metadata["purpose"])

    def test_missing_suggestion_is_rejected(self) -> None:
        model = StubModel("不应被调用")
        with self.assertRaises(SuggestionUnavailableError):
            NarrationService(
                model=model,
                model_alias="procurement-analysis",
            ).render(_task(None))
        self.assertEqual([], model.requests)


if __name__ == "__main__":
    unittest.main()
