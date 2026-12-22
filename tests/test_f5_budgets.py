from __future__ import annotations

import unittest
from types import SimpleNamespace

from agentos.adapters.models import FakeModel, HigressModelGateway
from agentos.ports import ChatMessage, ModelRequest, ModelResponse
from tests.base import ServiceTestCase


class TokenBudgetTests(ServiceTestCase):
    def test_model_token_budget_is_enforced(self) -> None:
        class UsageModel(FakeModel):
            def complete(self, request: ModelRequest) -> ModelResponse:
                response = super().complete(request)
                return response.model_copy(
                    update={
                        "usage": {
                            "prompt_tokens": 80,
                            "completion_tokens": 40,
                            "total_tokens": 120,
                        }
                    }
                )

        service = self.build_service(model=UsageModel(), max_total_tokens=100)
        result = service.run(self.exception_payload())
        self.assertEqual("failed", result.status)
        self.assertEqual(["BUDGET_EXCEEDED"], [error.code for error in result.errors])
        self.assertIsNone(result.suggestion)
        self.assertEqual(
            "model_total_tokens",
            result.errors[0].details[0]["reason"],
        )


class OutputBudgetTests(unittest.TestCase):
    def test_gateway_sends_output_token_cap(self) -> None:
        captured: dict[str, object] = {}

        def create(**kwargs: object) -> SimpleNamespace:
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))
                ],
                model="deepseek-flash",
                usage=None,
            )

        completions = SimpleNamespace(create=create)
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        gateway = HigressModelGateway(
            client=client,
            max_output_tokens=128,
            max_retries=2,
        )
        gateway.complete(
            ModelRequest(
                model_alias="procurement-analysis",
                messages=[ChatMessage(role="user", content="hello")],
                metadata={},
            )
        )
        self.assertEqual(128, captured["max_tokens"])


if __name__ == "__main__":
    unittest.main()
