from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from agentos.adapters.mcp_tools import McpProcurementToolGateway
from agentos.adapters.models import FakeModel, HigressModelGateway
from agentos.adapters.tracing import OpenTelemetryTraceSink
from agentos.adapters.tools import JSONFileProcurementTools
from agentos.config import Settings
from agentos.errors import ConfigurationError
from agentos.ports import ChatMessage, ModelRequest, ModelResponse
from tests.base import DATA_DIR, ServiceTestCase


class OtlpSettingsTests(unittest.TestCase):
    def test_endpoint_appends_traces_path(self) -> None:
        settings = Settings(
            _env_file=None,
            otel_exporter_otlp_endpoint="https://cloud.langfuse.com/api/public/otel",
            otel_exporter_otlp_headers=(
                "Authorization=Bearer secret,"
                "langfuse-project-id=project-1,"
                "x-langfuse-ingestion-version=4"
            ),
        )
        self.assertEqual(
            "https://cloud.langfuse.com/api/public/otel/v1/traces",
            settings.otlp_traces_endpoint(),
        )
        self.assertEqual(
            {
                "Authorization": "Bearer secret",
                "langfuse-project-id": "project-1",
                "x-langfuse-ingestion-version": "4",
            },
            settings.otlp_headers(),
        )

    def test_langfuse_credentials_derive_v4_endpoint_and_headers(self) -> None:
        settings = Settings(
            _env_file=None,
            langfuse_host="https://cloud.langfuse.com",
            langfuse_project_id="project-1",
            langfuse_secret_key="secret-key",
        )
        self.assertTrue(settings.effective_otel_otlp_export())
        self.assertEqual(
            "https://cloud.langfuse.com/api/public/otel/v1/traces",
            settings.otlp_traces_endpoint(),
        )
        self.assertEqual(
            {
                "Authorization": "Bearer secret-key",
                "langfuse-project-id": "project-1",
                "x-langfuse-ingestion-version": "4",
            },
            settings.otlp_headers(),
        )

    def test_current_langfuse_convention_uses_project_id_as_public_key(self) -> None:
        settings = Settings(
            _env_file=None,
            langfuse_host="https://cloud.langfuse.com",
            langfuse_public_key="cmx-project-id",
            langfuse_secret_key="secret-key",
        )
        self.assertTrue(settings.effective_otel_otlp_export())
        self.assertEqual("cmx-project-id", settings.langfuse_project())
        self.assertEqual("cmx-project-id", settings.otlp_headers()["langfuse-project-id"])

    def test_legacy_pk_public_key_is_not_used_as_project_id(self) -> None:
        settings = Settings(
            _env_file=None,
            langfuse_host="https://cloud.langfuse.com",
            langfuse_public_key="pk-lf-legacy-public-key",
            langfuse_secret_key="secret-key",
        )
        self.assertFalse(settings.effective_otel_otlp_export())

    def test_preserves_explicit_traces_endpoint(self) -> None:
        settings = Settings(
            _env_file=None,
            otel_exporter_otlp_traces_endpoint=(
                "https://example.test/custom/v1/traces"
            ),
        )
        self.assertEqual(
            "https://example.test/custom/v1/traces",
            settings.otlp_traces_endpoint(),
        )

    def test_otlp_export_without_endpoint_fails_explicitly(self) -> None:
        with self.assertRaises(ConfigurationError):
            OpenTelemetryTraceSink(otlp_export=True)

    def test_otlp_exporter_posts_traces_with_headers(self) -> None:
        received: dict[str, object] = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                received.update(
                    {
                        "path": self.path,
                        "x_test": self.headers.get("x-test"),
                        "body_length": len(body),
                    }
                )
                self.send_response(200)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return None

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            sink = OpenTelemetryTraceSink(
                otlp_export=True,
                otlp_endpoint=f"http://127.0.0.1:{port}/v1/traces",
                otlp_headers={"x-test": "otel-test"},
            )
            with sink.span("otlp.test"):
                pass
            sink.shutdown()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.assertEqual("/v1/traces", received["path"])
        self.assertEqual("otel-test", received["x_test"])
        self.assertGreater(received["body_length"], 0)


class MetricsProcessorTests(unittest.TestCase):
    def test_model_tokens_and_span_metrics_are_recorded(self) -> None:
        reader = InMemoryMetricReader()
        exporter = InMemorySpanExporter()
        sink = OpenTelemetryTraceSink(exporter=exporter, metric_reader=reader)
        try:
            with sink.span(
                "model.call",
                {
                    "model.alias": "procurement-analysis",
                    "model.actual": "actual-model",
                    "model.prompt_tokens": 10,
                    "model.completion_tokens": 5,
                    "model.total_tokens": 15,
                },
            ):
                pass
            with sink.span("tool.inventory", {"material_id": "MOTOR-42"}):
                pass
        finally:
            sink.shutdown()

        metrics = {}
        data = reader.get_metrics_data()
        self.assertIsNotNone(data)
        for resource_metrics in data.resource_metrics:
            for scope_metrics in resource_metrics.scope_metrics:
                for metric in scope_metrics.metrics:
                    metrics[metric.name] = metric

        self.assertIn("agentos.span.count", metrics)
        self.assertIn("agentos.span.duration", metrics)
        token_points = {
            point.attributes["token.type"]: point.value
            for point in metrics["agentos.model.tokens"].data.data_points
        }
        self.assertEqual({"input": 10, "output": 5, "total": 15}, token_points)


class LangfuseAttributeTests(ServiceTestCase):
    def test_analysis_trace_exposes_langfuse_attributes(self) -> None:
        result = self.service.run(self.exception_payload())
        self.assertEqual("completed", result.status, result.errors)

        spans = {span.name: span for span in self.finished_spans()}
        root = spans["procurement_analysis"]
        self.assertEqual("procurement_analysis", root.attributes["langfuse.trace.name"])
        self.assertEqual(result.task_id, root.attributes["langfuse.session.id"])
        self.assertEqual(result.task_id, root.attributes["task_id"])
        self.assertEqual("completed", root.attributes["analysis.status"])
        self.assertEqual("development", root.attributes["langfuse.environment"])
        self.assertIn("langfuse.observation.input", root.attributes)
        self.assertIn("langfuse.observation.output", root.attributes)

        model = spans["model.call"]
        self.assertEqual("generation", model.attributes["langfuse.observation.type"])
        self.assertEqual("chat", model.attributes["gen_ai.operation.name"])
        self.assertEqual(
            "procurement-analysis",
            model.attributes["gen_ai.request.model"],
        )
        self.assertEqual("fake-model", model.attributes["langfuse.observation.model.name"])
        self.assertEqual("procurement_analysis", model.attributes["langfuse.trace.name"])
        self.assertEqual(result.task_id, model.attributes["langfuse.session.id"])
        self.assertIn("langfuse.observation.input", model.attributes)
        self.assertIn("langfuse.observation.output", model.attributes)
        tool = spans["tool.inventory"]
        self.assertEqual(result.task_id, tool.attributes["langfuse.session.id"])
        self.assertIn("langfuse.observation.input", tool.attributes)
        self.assertIn("langfuse.observation.output", tool.attributes)
        retrieval = spans["evidence.search"]
        self.assertIn("langfuse.observation.input", retrieval.attributes)
        self.assertIn("langfuse.observation.output", retrieval.attributes)

    def test_content_capture_can_be_disabled(self) -> None:
        service = self.build_service(capture_otel_content=False)
        result = service.run(self.exception_payload())
        self.assertEqual("completed", result.status, result.errors)
        root = next(
            span for span in self.finished_spans() if span.name == "procurement_analysis"
        )
        model = next(
            span for span in self.finished_spans() if span.name == "model.call"
        )
        self.assertNotIn("langfuse.observation.input", root.attributes)
        self.assertNotIn("langfuse.observation.output", root.attributes)
        self.assertNotIn("langfuse.observation.input", model.attributes)
        self.assertNotIn("langfuse.observation.output", model.attributes)

    def test_reasoning_content_is_captured_in_langfuse_output(self) -> None:
        class ReasoningModel(FakeModel):
            def complete(self, request: ModelRequest) -> ModelResponse:
                response = super().complete(request)
                return response.model_copy(update={"reasoning": "step-by-step"})

        service = self.build_service(model=ReasoningModel())
        result = service.run(self.exception_payload())
        self.assertEqual("completed", result.status, result.errors)
        model_span = next(
            span for span in self.finished_spans() if span.name == "model.call"
        )
        self.assertIn(
            '"reasoning_content": "step-by-step"',
            model_span.attributes["langfuse.observation.output"],
        )

    def test_model_usage_is_mapped_for_langfuse(self) -> None:
        class UsageModel(FakeModel):
            def complete(self, request: ModelRequest) -> ModelResponse:
                response = super().complete(request)
                return response.model_copy(
                    update={
                        "usage": {
                            "prompt_tokens": 120,
                            "completion_tokens": 30,
                            "total_tokens": 150,
                        }
                    }
                )

        service = self.build_service(
            model=UsageModel(),
            model_costs={"fake-model": (1.0, 2.0)},
        )
        result = service.run(self.exception_payload())
        self.assertEqual("completed", result.status, result.errors)
        model_span = next(
            span for span in self.finished_spans() if span.name == "model.call"
        )
        self.assertEqual(120, model_span.attributes["model.prompt_tokens"])
        self.assertEqual(30, model_span.attributes["model.completion_tokens"])
        self.assertEqual(150, model_span.attributes["model.total_tokens"])
        self.assertEqual(
            '{"input": 120, "output": 30, "total": 150}',
            model_span.attributes["langfuse.observation.usage_details"],
        )
        cost = json.loads(model_span.attributes["langfuse.observation.cost_details"])
        self.assertAlmostEqual(0.00012, cost["input"])
        self.assertAlmostEqual(0.00006, cost["output"])
        self.assertAlmostEqual(0.00018, cost["total"])

    def test_cache_usage_and_pricing_period_are_mapped(self) -> None:
        class CacheUsageModel(FakeModel):
            def complete(self, request: ModelRequest) -> ModelResponse:
                response = super().complete(request)
                return response.model_copy(
                    update={
                        "model": "deepseek-flash",
                        "usage": {
                            "prompt_tokens": 120,
                            "completion_tokens": 30,
                            "total_tokens": 150,
                            "prompt_cache_hit_tokens": 80,
                            "prompt_cache_miss_tokens": 40,
                        },
                    }
                )

        service = self.build_service(
            model=CacheUsageModel(),
            pricing_rules={
                "deepseek-flash": {
                    "peak_hours_utc": [[1, 4], [6, 10]],
                    "peak_weekdays": [0, 1, 2, 3, 4],
                    "holidays": [],
                }
            },
        )
        with patch(
            "agentos.application.graph.pricing_period",
            return_value="offpeak",
        ):
            result = service.run(self.exception_payload())
        self.assertEqual("completed", result.status, result.errors)
        model_span = next(
            span for span in self.finished_spans() if span.name == "model.call"
        )
        self.assertEqual(
            '{"input": 40, "input_cached_tokens": 80, "output": 30, "total": 150}',
            model_span.attributes["langfuse.observation.usage_details"],
        )
        self.assertEqual(
            "offpeak",
            model_span.attributes["langfuse.observation.metadata.pricing_period"],
        )
        self.assertNotIn("langfuse.observation.cost_details", model_span.attributes)


class GatewayAndMcpSpanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.exporter = InMemorySpanExporter()
        self.sink = OpenTelemetryTraceSink(exporter=self.exporter)
        self.addCleanup(self.sink.shutdown)

    def test_gateway_captures_reasoning_content(self) -> None:
        completion = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"ok": true}',
                        reasoning_content="reasoning steps",
                    )
                )
            ],
            model="deepseek-flash",
            usage=None,
        )
        completions = SimpleNamespace(create=lambda **kwargs: completion)
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        gateway = HigressModelGateway(client=client)
        response = gateway.complete(
            ModelRequest(
                model_alias="procurement-analysis",
                messages=[ChatMessage(role="user", content="hello")],
                metadata={},
            )
        )
        self.assertEqual("reasoning steps", response.reasoning)

    def test_gateway_call_has_child_span(self) -> None:
        completion = SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))
            ],
            model="deepseek-flash",
            usage=SimpleNamespace(
                model_dump=lambda: {
                    "prompt_tokens": 3,
                    "completion_tokens": 2,
                    "total_tokens": 5,
                }
            ),
        )
        completions = SimpleNamespace(
            create=lambda **kwargs: completion,
        )
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        gateway = HigressModelGateway(client=client, trace_sink=self.sink)
        gateway.complete(
            ModelRequest(
                model_alias="procurement-analysis",
                messages=[ChatMessage(role="user", content="hello")],
                metadata={},
            )
        )
        span = next(
            item for item in self.exporter.get_finished_spans() if item.name == "gateway.request"
        )
        self.assertEqual("higress", span.attributes["gateway.kind"])
        self.assertEqual("deepseek-flash", span.attributes["model.actual"])
        self.assertEqual(5, span.attributes["model.total_tokens"])

    def test_mcp_call_has_tool_span(self) -> None:
        payload = JSONFileProcurementTools(DATA_DIR).inventory("MOTOR-42").model_dump_json()
        gateway = McpProcurementToolGateway(
            "http://example.test/agentos-tools/sse",
            trace_sink=self.sink,
        )
        with patch(
            "agentos.adapters.mcp_tools.anyio.run",
            return_value=f"## Original Response\n\n{payload}",
        ):
            inventory = gateway.inventory("MOTOR-42")

        self.assertEqual(40, inventory.available_qty)
        span = next(
            item for item in self.exporter.get_finished_spans() if item.name == "mcp.tools.call"
        )
        self.assertEqual("tool", span.attributes["langfuse.observation.type"])
        self.assertEqual("inventory", span.attributes["mcp.tool.name"])
        self.assertIn(
            '"material_id": "MOTOR-42"',
            span.attributes["langfuse.observation.input"],
        )
        self.assertIn('"available_qty"', span.attributes["langfuse.observation.output"])


if __name__ == "__main__":
    unittest.main()
