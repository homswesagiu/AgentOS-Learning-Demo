from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from pydantic import ValidationError

from agentos.adapters.models import FakeModel, HigressModelGateway
from agentos.adapters.tools import JSONFileProcurementTools
from agentos.config import Settings
from agentos.domain.contracts import (
    ProcurementException,
    SuggestionDraft,
)
from agentos.errors import (
    ConfigurationError,
    ToolDataInvalidError,
    ToolDataMissingError,
    ToolUnavailableError,
)
from agentos.ports import ChatMessage, ModelRequest
from tests.base import DATA_DIR, PROJECT_ROOT, workspace_tempdir


class ContractTests(unittest.TestCase):
    def test_procurement_exception_validates_required_fields(self) -> None:
        payload = json.loads(
            (DATA_DIR / "procurement_exception.json").read_text(encoding="utf-8")
        )
        exception = ProcurementException.model_validate(payload)
        self.assertEqual("EX-MOTOR42-001", exception.exception_id)
        self.assertEqual("MOTOR-42", exception.material_id)

    def test_procurement_exception_rejects_invalid_quantity_and_extra_field(self) -> None:
        payload = json.loads(
            (DATA_DIR / "procurement_exception.json").read_text(encoding="utf-8")
        )
        invalid_quantity = {**payload, "quantity": -1}
        with self.assertRaises(ValidationError):
            ProcurementException.model_validate(invalid_quantity)

        extra_field = {**payload, "unexpected": "x"}
        with self.assertRaises(ValidationError):
            ProcurementException.model_validate(extra_field)

    def test_model_output_draft_forbids_system_assigned_fields(self) -> None:
        draft = {
            "exception_id": "EX-1",
            "material_id": "MOTOR-42",
            "recommendation": "x",
            "rationale": "y",
            "suggestion_id": "S-1",
        }
        with self.assertRaises(ValidationError):
            SuggestionDraft.model_validate(draft)


class ToolTests(unittest.TestCase):
    def test_tools_return_fake_read_only_data(self) -> None:
        tools = JSONFileProcurementTools(DATA_DIR)
        self.assertEqual(("inventory", "contract", "budget"), tools.read_tool_names())
        self.assertEqual(40, tools.inventory("MOTOR-42").available_qty)
        self.assertEqual("恒远装备", tools.contract("MOTOR-42").supplier)
        self.assertEqual(150000.0, tools.budget("MOTOR-42").remaining_budget)

    def test_tools_missing_material_is_explicit(self) -> None:
        tools = JSONFileProcurementTools(DATA_DIR)
        with self.assertRaises(ToolDataMissingError) as ctx:
            tools.inventory("NO-SUCH-MATERIAL")
        self.assertEqual("TOOL_DATA_MISSING", ctx.exception.code)

    def test_tools_missing_file_is_explicit(self) -> None:
        with workspace_tempdir() as tmp:
            tools = JSONFileProcurementTools(Path(tmp))
            with self.assertRaises(ToolUnavailableError) as ctx:
                tools.inventory("MOTOR-42")
        self.assertEqual("TOOL_UNAVAILABLE", ctx.exception.code)

    def test_tools_invalid_json_is_explicit(self) -> None:
        with workspace_tempdir() as tmp:
            (Path(tmp) / "inventory.json").write_text("{", encoding="utf-8")
            tools = JSONFileProcurementTools(Path(tmp))
            with self.assertRaises(ToolDataInvalidError) as ctx:
                tools.inventory("MOTOR-42")
        self.assertEqual("TOOL_DATA_INVALID", ctx.exception.code)


class ModelTests(unittest.TestCase):
    def test_higress_gateway_uses_logical_model_alias(self) -> None:
        completions = SimpleNamespace()
        captured: dict[str, object] = {}

        def create(**kwargs: object) -> SimpleNamespace:
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))
                ],
                model="upstream-actual-model",
                usage=SimpleNamespace(model_dump=lambda: {"total_tokens": 3}),
            )

        completions.create = create
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        gateway = HigressModelGateway(client=client)
        response = gateway.complete(
            ModelRequest(
                model_alias="procurement-analysis",
                messages=[ChatMessage(role="user", content="hello")],
                metadata={},
            )
        )

        self.assertEqual("procurement-analysis", captured["model"])
        self.assertEqual("upstream-actual-model", response.model)
        self.assertEqual({"total_tokens": 3}, response.usage)

    def test_higress_gateway_requires_gateway_credentials(self) -> None:
        with self.assertRaises(ConfigurationError):
            HigressModelGateway(base_url=None, api_key=None)

    def test_fake_model_is_deterministic(self) -> None:
        model = FakeModel()
        request = ModelRequest(
            model_alias="procurement-analysis",
            messages=[ChatMessage(role="user", content="hello")],
            metadata={"exception_id": "EX-1", "material_id": "MOTOR-42"},
        )
        first = model.complete(request)
        second = model.complete(request)
        self.assertEqual(first.content, second.content)
        self.assertEqual(2, len(model.calls))


class ConfigAndBoundaryTests(unittest.TestCase):
    def test_higress_settings_validate_required_credentials(self) -> None:
        settings = Settings(
            model_backend="higress",
            higress_base_url=None,
            higress_api_key=None,
        )
        with self.assertRaises(ConfigurationError):
            settings.require_higress()

    def test_application_source_has_no_provider_specific_name(self) -> None:
        source_root = PROJECT_ROOT / "src" / "agentos"
        for path in source_root.rglob("*.py"):
            content = path.read_text(encoding="utf-8").lower()
            self.assertNotIn("deepseek", content, str(path))


if __name__ == "__main__":
    unittest.main()
