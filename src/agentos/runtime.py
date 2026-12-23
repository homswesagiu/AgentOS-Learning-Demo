"""装配配置、适配器、应用服务和 trace 后端。

运行时负责连接只读分析服务与受治理变更服务，是唯一选择具体适配器的位置；
应用模块只依赖端口和业务契约。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from agentos.adapters.evidence import ChromaEvidenceProvider
from agentos.adapters.fake_erp import FakeErpGateway
from agentos.adapters.mcp_tools import McpProcurementToolGateway
from agentos.adapters.model_profiles import JSONModelProfileRegistry
from agentos.adapters.models import FakeModel, HigressModelGateway
from agentos.adapters.opa import OpaPolicyDecisionPoint
from agentos.adapters.persistence import (
    SQLiteAuditSink,
    SQLiteChangeStore,
    SQLiteTaskStore,
)
from agentos.adapters.tools import JSONFileProcurementTools
from agentos.adapters.tracing import OpenTelemetryTraceSink
from agentos.adapters.users import JSONUserDirectory
from agentos.application.change_service import ChangeService
from agentos.application.run_events import RunEventSink
from agentos.application.service import AnalysisService
from agentos.config import Settings
from agentos.ports import ModelGateway, TraceSink


def _load_pricing_rules(data_dir: Path) -> dict[str, dict[str, Any]] | None:
    """从数据文件读取模型价期规则。"""
    path = data_dir / "pricing_periods.json"
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("pricing_periods.json must contain a model-keyed object")
    return payload


@dataclass
class Runtime:
    """只读分析运行时的依赖集合。"""
    settings: Settings
    model: ModelGateway
    service: AnalysisService
    task_store: SQLiteTaskStore
    audit_sink: SQLiteAuditSink
    trace_sink: OpenTelemetryTraceSink

    def __enter__(self) -> "Runtime":
        """进入运行时上下文管理器。"""
        return self

    def __exit__(self, *exc_info: Any) -> None:
        """退出运行时上下文并关闭资源。"""
        self.close()

    def close(self) -> None:
        """关闭审计、任务存储和 trace provider。"""
        try:
            self.audit_sink.close()
        finally:
            try:
                self.task_store.close()
            finally:
                self.trace_sink.shutdown()


def _build_model(
    settings: Settings,
    *,
    allowed_models: set[str] | None = None,
    trace_sink: TraceSink | None = None,
) -> Any:
    """按配置创建模型网关。"""
    if settings.model_backend == "fake":
        return FakeModel()
    if settings.model_backend == "higress":
        base_url, api_key = settings.require_higress()
        return HigressModelGateway(
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=settings.higress_timeout_seconds,
            allowed_models=allowed_models,
            trace_sink=trace_sink,
            max_output_tokens=settings.model_max_output_tokens,
            max_retries=settings.model_max_retries,
        )
    raise ValueError(f"Unsupported model backend: {settings.model_backend}")


def _build_tools(
    settings: Settings,
    *,
    trace_sink: TraceSink | None = None,
) -> Any:
    """按配置创建本地或 MCP 工具网关。"""
    if settings.tool_backend == "local":
        return JSONFileProcurementTools(settings.agentos_data_dir)
    if settings.tool_backend == "mcp":
        return McpProcurementToolGateway(
            settings.mcp_server_url,
            timeout_seconds=settings.mcp_timeout_seconds,
            trace_sink=trace_sink,
            capture_content=settings.otel_capture_content,
        )
    raise ValueError(f"Unsupported tool backend: {settings.tool_backend}")


def build_runtime(
    settings: Settings,
    *,
    run_event_sink: RunEventSink | None = None,
) -> Runtime:
    """装配完整的只读分析运行时。"""
    allowed_models: set[str] | None = None
    model_costs: dict[str, tuple[float, float]] | None = None
    if settings.model_backend == "higress":
        profiles = JSONModelProfileRegistry(settings.model_profiles_path)
        validated = profiles.validate_alias(
            settings.model_alias,
            required_capabilities={"structured_output"},
            min_context_window=settings.model_min_context_tokens,
            require_fallback=settings.model_fallback_required,
        )
        allowed_models = {profile.model for profile in validated}
        priced = {
            profile.model: (
                profile.input_cost_per_million_usd,
                profile.output_cost_per_million_usd,
            )
            for profile in validated
            if profile.input_cost_per_million_usd is not None
            and profile.output_cost_per_million_usd is not None
        }
        model_costs = priced or None
    pricing_rules = _load_pricing_rules(Path(settings.agentos_data_dir))
    task_store: SQLiteTaskStore | None = None
    audit_sink: SQLiteAuditSink | None = None
    trace_sink = OpenTelemetryTraceSink(
        console_export=settings.otel_console_export,
        service_name=settings.otel_service_name,
        environment=settings.otel_environment,
        otlp_export=settings.effective_otel_otlp_export(),
        otlp_endpoint=settings.otlp_traces_endpoint(),
        otlp_headers=settings.otlp_headers(),
        metrics_console_export=settings.otel_metrics_console_export,
    )
    try:
        model = _build_model(
            settings,
            allowed_models=allowed_models,
            trace_sink=trace_sink,
        )
        task_store = SQLiteTaskStore(settings.agentos_db_path)
        audit_sink = SQLiteAuditSink(settings.agentos_db_path)
        tools = _build_tools(settings, trace_sink=trace_sink)
        evidence_provider = ChromaEvidenceProvider(
            settings.agentos_evidence_path,
            top_k=settings.evidence_top_k,
            min_similarity=settings.evidence_min_similarity,
        )
        service = AnalysisService(
            model_alias=settings.model_alias,
            model=model,
            tools=tools,
            evidence_provider=evidence_provider,
            task_store=task_store,
            audit_sink=audit_sink,
            trace_sink=trace_sink,
            max_total_tokens=settings.model_max_total_tokens,
            model_costs=model_costs,
            pricing_rules=pricing_rules,
            max_steps=settings.graph_max_steps,
            capture_otel_content=settings.otel_capture_content,
            run_event_sink=run_event_sink,
        )
    except Exception:
        if audit_sink is not None:
            audit_sink.close()
        if task_store is not None:
            task_store.close()
        trace_sink.shutdown()
        raise
    assert task_store is not None and audit_sink is not None
    return Runtime(
        settings=settings,
        model=model,
        service=service,
        task_store=task_store,
        audit_sink=audit_sink,
        trace_sink=trace_sink,
    )


@dataclass
class ChangeRuntime:
    """受治理变更运行时的依赖集合。"""
    settings: Settings
    change_service: ChangeService
    task_store: SQLiteTaskStore
    change_store: SQLiteChangeStore
    audit_sink: SQLiteAuditSink
    trace_sink: OpenTelemetryTraceSink
    erp: FakeErpGateway
    _checkpointer_conn: sqlite3.Connection

    def __enter__(self) -> "ChangeRuntime":
        """进入变更运行时上下文。"""
        return self

    def __exit__(self, *exc_info: Any) -> None:
        """退出变更运行时并关闭资源。"""
        self.close()

    def close(self) -> None:
        """关闭变更运行时资源。"""
        try:
            self.erp.close()
        finally:
            try:
                self._checkpointer_conn.close()
            finally:
                try:
                    self.audit_sink.close()
                finally:
                    try:
                        self.change_store.close()
                    finally:
                        try:
                            self.task_store.close()
                        finally:
                            self.trace_sink.shutdown()


def build_change_runtime(settings: Settings) -> ChangeRuntime:
    """装配变更、审批和 Outbox 运行时。"""
    db_path = Path(settings.agentos_db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    checkpointer_conn = sqlite3.connect(
        str(db_path),
        timeout=30.0,
        check_same_thread=False,
    )
    checkpointer_conn.execute("PRAGMA busy_timeout = 30000")
    task_store = SQLiteTaskStore(db_path)
    change_store = SQLiteChangeStore(db_path)
    audit_sink = SQLiteAuditSink(db_path)
    trace_sink = OpenTelemetryTraceSink(
        console_export=settings.otel_console_export,
        service_name=settings.otel_service_name,
        environment=settings.otel_environment,
        otlp_export=settings.effective_otel_otlp_export(),
        otlp_endpoint=settings.otlp_traces_endpoint(),
        otlp_headers=settings.otlp_headers(),
        metrics_console_export=settings.otel_metrics_console_export,
    )
    try:
        users = JSONUserDirectory(settings.agentos_users_path)
        erp = FakeErpGateway(
            settings.fake_erp_db_path,
            settings.fake_erp_requests_path,
        )
        tools = _build_tools(settings, trace_sink=trace_sink)
        policy_engine = OpaPolicyDecisionPoint(
            policy_dir=settings.policy_dir,
            opa_path=settings.opa_path,
            timeout_seconds=settings.opa_timeout_seconds,
        )
        checkpointer = SqliteSaver(checkpointer_conn)
        change_service = ChangeService(
            change_store=change_store,
            task_store=task_store,
            user_directory=users,
            erp=erp,
            tools=tools,
            policy_engine=policy_engine,
            audit_sink=audit_sink,
            trace_sink=trace_sink,
            checkpointer=checkpointer,
            approval_timeout_seconds=settings.approval_timeout_seconds,
            outbox_max_attempts=settings.outbox_max_attempts,
            outbox_backoff_seconds=settings.outbox_backoff_seconds,
            outbox_lease_seconds=settings.outbox_lease_seconds,
            outbox_batch_size=settings.outbox_batch_size,
            max_steps=settings.graph_max_steps,
        )
    except Exception:
        checkpointer_conn.close()
        trace_sink.shutdown()
        audit_sink.close()
        change_store.close()
        task_store.close()
        raise
    return ChangeRuntime(
        settings=settings,
        change_service=change_service,
        task_store=task_store,
        change_store=change_store,
        audit_sink=audit_sink,
        trace_sink=trace_sink,
        erp=erp,
        _checkpointer_conn=checkpointer_conn,
    )
