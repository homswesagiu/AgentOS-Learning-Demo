"""OpenTelemetry trace 与指标导出适配器。"""

from __future__ import annotations

import sys
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Iterator, Mapping
from uuid import uuid4

from opentelemetry import baggage, trace
from opentelemetry import context as otel_context
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    ConsoleMetricExporter,
    MetricReader,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import (
    ReadableSpan,
    SpanProcessor,
    TracerProvider,
)
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import StatusCode

from agentos.errors import ConfigurationError

_TRACE_BAGGAGE_KEYS = {
    "langfuse.session.id",
    "langfuse.user.id",
    "langfuse.trace.name",
    "langfuse.trace.tags",
    "langfuse.release",
    "langfuse.environment",
}
_TRACE_BAGGAGE_PREFIXES = ("langfuse.trace.metadata.",)


def _is_trace_baggage_key(key: str) -> bool:
    """判断一个 baggage key 是否需要复制到全部 span。"""
    return key in _TRACE_BAGGAGE_KEYS or key.startswith(_TRACE_BAGGAGE_PREFIXES)


class BaggageSpanProcessor(SpanProcessor):
    """将 trace 级 Langfuse baggage 复制到每个 observation。"""

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        """在 span 开始时复制 baggage 属性。"""
        ctx = parent_context if parent_context is not None else otel_context.get_current()
        for key, value in baggage.get_all(context=ctx).items():
            if _is_trace_baggage_key(key) and value is not None:
                span.set_attribute(key, value)

    def on_end(self, span: ReadableSpan) -> None:
        """span 结束时的空钩子。"""
        return None

    def shutdown(self) -> None:
        """关闭 tracing processor。"""
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """刷新 tracing processor。"""
        return True


class SpanMetricsProcessor(SpanProcessor):
    """从已完成的 OTel span 派生操作和模型指标。"""

    def __init__(self, meter: Any) -> None:
        """初始化指标处理器并创建指标。"""
        self._span_count = meter.create_counter(
            "agentos.span.count",
            unit="1",
            description="Completed AgentOS spans by name and status",
        )
        self._span_duration = meter.create_histogram(
            "agentos.span.duration",
            unit="ms",
            description="Completed AgentOS span duration",
        )
        self._model_tokens = meter.create_counter(
            "agentos.model.tokens",
            unit="1",
            description="Model token usage by model and token type",
        )

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        """记录 span 开始时间。"""
        return None

    def on_end(self, span: ReadableSpan) -> None:
        """统计已完成 span 的数量、时延和模型 token。"""
        attributes = dict(span.attributes or {})
        status_code = getattr(getattr(span, "status", None), "status_code", None)
        status = "error" if status_code == StatusCode.ERROR else "ok"
        labels = {"span.name": span.name, "status": status}
        self._span_count.add(1, labels)

        duration_ms = 0.0
        if span.start_time is not None and span.end_time is not None:
            duration_ms = max(0.0, (span.end_time - span.start_time) / 1_000_000)
        self._span_duration.record(duration_ms, labels)

        if span.name == "model.call":
            model = (
                attributes.get("model.actual")
                or attributes.get("model.alias")
                or "unknown"
            )
            for attribute, token_type in (
                ("model.prompt_tokens", "input"),
                ("model.completion_tokens", "output"),
                ("model.total_tokens", "total"),
            ):
                value = attributes.get(attribute)
                if isinstance(value, (int, float)):
                    self._model_tokens.add(
                        value,
                        {"model": str(model), "token.type": token_type},
                    )

    def shutdown(self) -> None:
        """关闭指标处理器。"""
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """刷新指标处理器。"""
        return True


class OpenTelemetryTraceSink:
    """基于 OpenTelemetry 的 trace 和指标导出器。"""

    def __init__(
        self,
        *,
        exporter: SpanExporter | None = None,
        console_export: bool = False,
        service_name: str = "agentos-demo",
        environment: str = "development",
        otlp_export: bool = False,
        otlp_endpoint: str | None = None,
        otlp_headers: Mapping[str, str] | None = None,
        otlp_exporter: SpanExporter | None = None,
        metric_reader: MetricReader | None = None,
        metrics_console_export: bool = False,
        metrics_export_interval_millis: float = 60000,
    ) -> None:
        """初始化 tracer、span processor 和可选导出器。"""
        resource = Resource.create(
            {
                "service.name": service_name,
                "deployment.environment": environment,
            }
        )
        self._environment = environment
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(BaggageSpanProcessor())
        if exporter is not None:
            provider.add_span_processor(SimpleSpanProcessor(exporter))
        if console_export:
            provider.add_span_processor(
                SimpleSpanProcessor(ConsoleSpanExporter(out=sys.stderr))
            )
        if otlp_exporter is None and otlp_export:
            if not otlp_endpoint:
                raise ConfigurationError(
                    "OTEL_OTLP_EXPORT=true requires an OTLP endpoint"
                )
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            otlp_exporter = OTLPSpanExporter(
                endpoint=otlp_endpoint,
                headers=dict(otlp_headers or {}),
            )
        if otlp_exporter is not None:
            provider.add_span_processor(BatchSpanProcessor(otlp_exporter))

        metric_readers: list[MetricReader] = []
        if metric_reader is not None:
            metric_readers.append(metric_reader)
        if metrics_console_export:
            metric_readers.append(
                PeriodicExportingMetricReader(
                    ConsoleMetricExporter(out=sys.stderr),
                    export_interval_millis=metrics_export_interval_millis,
                )
            )
        self._meter_provider: MeterProvider | None = None
        if metric_readers:
            self._meter_provider = MeterProvider(
                resource=resource,
                metric_readers=metric_readers,
            )
            provider.add_span_processor(
                SpanMetricsProcessor(self._meter_provider.get_meter("agentos"))
            )

        self._provider = provider
        self._tracer = provider.get_tracer("agentos")

    def span(
        self,
        name: str,
        attributes: Mapping[str, Any] | None = None,
    ) -> AbstractContextManager[Any]:
        """创建 span，并注入 trace 标识和 baggage。"""
        values = dict(attributes) if attributes else {}
        values.setdefault("langfuse.environment", self._environment)

        @contextmanager
        def context_manager() -> Iterator[Any]:
            """管理 span 的开始、属性和结束。"""
            ctx = otel_context.get_current()
            for key, value in values.items():
                if _is_trace_baggage_key(key) and isinstance(value, str):
                    ctx = baggage.set_baggage(key, value, context=ctx)
            token = otel_context.attach(ctx)
            try:
                with self._tracer.start_as_current_span(
                    name,
                    attributes=values or None,
                ) as span:
                    yield span
            finally:
                otel_context.detach(token)

        return context_manager()

    def current_trace_id(self) -> str:
        """返回当前 span 的 trace ID。"""
        span_context = trace.get_current_span().get_span_context()
        if span_context.is_valid:
            return f"{span_context.trace_id:032x}"
        # 调用方不在任何活动 span 内时的防御性兜底。
        return uuid4().hex

    def force_flush(self) -> None:
        """强制刷新 trace 和指标 provider。"""
        self._provider.force_flush()
        if self._meter_provider is not None:
            self._meter_provider.force_flush()

    def shutdown(self) -> None:
        """关闭 trace 和指标 provider。"""
        try:
            self._provider.shutdown()
        finally:
            if self._meter_provider is not None:
                self._meter_provider.shutdown()
