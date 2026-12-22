from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from agentos.adapters.model_profiles import JSONModelProfileRegistry
from agentos.adapters.models import HigressModelGateway
from agentos.errors import (
    ConfigurationError,
    ModelCapabilityError,
    ModelInvocationError,
)
from agentos.ports import ChatMessage, ModelRequest
from tests.base import DATA_DIR, workspace_tempdir


def _profile(
    *,
    role: str,
    model: str,
    capabilities: list[str] | None = None,
    context: int = 1000000,
    provider: str | None = None,
) -> dict[str, object]:
    return {
        "alias": "procurement-analysis",
        "role": role,
        "provider": provider or ("provider-primary" if role == "primary" else "provider-fallback"),
        "model": model,
        "capabilities": capabilities if capabilities is not None else ["structured_output"],
        "context_window_tokens": context,
    }


class ModelProfileRegistryTests(unittest.TestCase):
    def test_current_profiles_satisfy_analysis_requirements(self) -> None:
        registry = JSONModelProfileRegistry(DATA_DIR / "model_profiles.json")
        profiles = registry.validate_alias(
            "procurement-analysis",
            required_capabilities={"structured_output"},
            min_context_window=32000,
        )
        self.assertEqual(
            {"deepseek-flash", "kimi-k3.1-pro"},
            {profile.model for profile in profiles},
        )
        self.assertEqual(
            {"deepseek-flash", "kimi-k3.1-pro"},
            registry.models_for("procurement-analysis"),
        )

    def test_missing_fallback_is_rejected(self) -> None:
        with workspace_tempdir() as tmp:
            path = Path(tmp) / "profiles.json"
            path.write_text(
                json.dumps([_profile(role="primary", model="primary")]),
                encoding="utf-8",
            )
            registry = JSONModelProfileRegistry(path)
            with self.assertRaises(ModelCapabilityError) as ctx:
                registry.validate_alias(
                    "procurement-analysis",
                    required_capabilities={"structured_output"},
                    min_context_window=1000,
                )
            self.assertIn("fallback_missing", str(ctx.exception.details))

    def test_fallback_must_support_required_capabilities(self) -> None:
        with workspace_tempdir() as tmp:
            path = Path(tmp) / "profiles.json"
            path.write_text(
                json.dumps(
                    [
                        _profile(role="primary", model="primary"),
                        _profile(role="fallback", model="fallback", capabilities=[]),
                    ]
                ),
                encoding="utf-8",
            )
            registry = JSONModelProfileRegistry(path)
            with self.assertRaises(ModelCapabilityError) as ctx:
                registry.validate_alias(
                    "procurement-analysis",
                    required_capabilities={"structured_output"},
                    min_context_window=1000,
                )
            self.assertIn("capability_missing", str(ctx.exception.details))

    def test_fallback_context_window_must_satisfy_requirement(self) -> None:
        with workspace_tempdir() as tmp:
            path = Path(tmp) / "profiles.json"
            path.write_text(
                json.dumps(
                    [
                        _profile(role="primary", model="primary"),
                        _profile(role="fallback", model="fallback", context=100),
                    ]
                ),
                encoding="utf-8",
            )
            registry = JSONModelProfileRegistry(path)
            with self.assertRaises(ModelCapabilityError) as ctx:
                registry.validate_alias(
                    "procurement-analysis",
                    required_capabilities={"structured_output"},
                    min_context_window=1000,
                )
            self.assertIn("context_window_too_small", str(ctx.exception.details))

    def test_fallback_must_be_distinct_from_primary(self) -> None:
        with workspace_tempdir() as tmp:
            path = Path(tmp) / "profiles.json"
            path.write_text(
                json.dumps(
                    [
                        _profile(
                            role="primary",
                            model="same",
                            provider="same-provider",
                        ),
                        _profile(
                            role="fallback",
                            model="same",
                            provider="same-provider",
                        ),
                    ]
                ),
                encoding="utf-8",
            )
            registry = JSONModelProfileRegistry(path)
            with self.assertRaises(ModelCapabilityError) as ctx:
                registry.validate_alias(
                    "procurement-analysis",
                    required_capabilities={"structured_output"},
                    min_context_window=1000,
                )
            self.assertIn("fallback_not_distinct", str(ctx.exception.details))

    def test_duplicate_alias_role_is_rejected(self) -> None:
        with workspace_tempdir() as tmp:
            path = Path(tmp) / "profiles.json"
            path.write_text(
                json.dumps(
                    [
                        _profile(role="primary", model="one"),
                        _profile(role="primary", model="two"),
                    ]
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ConfigurationError):
                JSONModelProfileRegistry(path)

    def test_missing_profile_file_is_explicit(self) -> None:
        with workspace_tempdir() as tmp:
            with self.assertRaises(ConfigurationError):
                JSONModelProfileRegistry(Path(tmp) / "missing.json")


class ModelGatewayProfileConstraintTests(unittest.TestCase):
    @staticmethod
    def _gateway(actual_model: str, allowed_models: set[str] | None) -> HigressModelGateway:
        completions = SimpleNamespace()
        completions.create = lambda **kwargs: SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))
            ],
            model=actual_model,
            usage=None,
        )
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        return HigressModelGateway(client=client, allowed_models=allowed_models)

    def _request(self) -> ModelRequest:
        return ModelRequest(
            model_alias="procurement-analysis",
            messages=[ChatMessage(role="user", content="hello")],
            metadata={},
        )

    def test_configured_primary_or_fallback_model_is_accepted(self) -> None:
        gateway = self._gateway(
            "kimi-k3.1-pro",
            {"deepseek-flash", "kimi-k3.1-pro"},
        )
        response = gateway.complete(self._request())
        self.assertEqual("kimi-k3.1-pro", response.model)

    def test_unconfigured_model_is_rejected(self) -> None:
        gateway = self._gateway(
            "unexpected-model",
            {"deepseek-flash", "kimi-k3.1-pro"},
        )
        with self.assertRaises(ModelInvocationError):
            gateway.complete(self._request())

    def test_gateway_failure_is_explicit(self) -> None:
        def create(**kwargs: object) -> SimpleNamespace:
            raise RuntimeError("simulated gateway outage")

        completions = SimpleNamespace(create=create)
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        gateway = HigressModelGateway(client=client)

        with self.assertRaises(ModelInvocationError) as ctx:
            gateway.complete(self._request())
        self.assertIn("simulated gateway outage", str(ctx.exception.details))

    def test_trace_and_task_ids_are_propagated_to_gateway(self) -> None:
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
        gateway = HigressModelGateway(client=client)
        request = ModelRequest(
            model_alias="procurement-analysis",
            messages=[ChatMessage(role="user", content="hello")],
            metadata={"trace_id": "trace-1", "task_id": "task-1"},
        )

        gateway.complete(request)

        self.assertEqual(
            {
                "x-request-id": "trace-1",
                "x-agentos-trace-id": "trace-1",
                "x-agentos-task-id": "task-1",
            },
            captured["extra_headers"],
        )


if __name__ == "__main__":
    unittest.main()
