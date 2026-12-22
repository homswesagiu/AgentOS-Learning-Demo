from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from agentos.adapters.evidence import ChromaEvidenceProvider
from agentos.adapters.models import FakeModel
from agentos.adapters.persistence import SQLiteAuditSink, SQLiteTaskStore
from agentos.adapters.tools import JSONFileProcurementTools
from agentos.adapters.tracing import OpenTelemetryTraceSink
from agentos.application.service import AnalysisService

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data" / "fake"
EXCEPTION_PATH = DATA_DIR / "procurement_exception.json"
TEST_TMP_ROOT = PROJECT_ROOT / "var" / "test-tmp"
TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)


class WorkspaceTempDirectory:
    """Temp directory inside the workspace.

    The Windows sandbox can deny access to directories created by
    tempfile.TemporaryDirectory, so tests create directories with Path.mkdir
    and a simple unique name instead.
    """

    def __init__(self) -> None:
        self.path = TEST_TMP_ROOT / f"test-{uuid4().hex}"
        self.path.mkdir(parents=True, exist_ok=False)

    def __enter__(self) -> str:
        return str(self.path)

    def __exit__(self, *exc_info: Any) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


def workspace_tempdir() -> WorkspaceTempDirectory:
    return WorkspaceTempDirectory()


class ServiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmpdir = workspace_tempdir()
        self.tmpdir = tmpdir
        self.addCleanup(shutil.rmtree, tmpdir.path, ignore_errors=True)
        self.db_path = tmpdir.path / "agentos.sqlite3"
        self.task_store = SQLiteTaskStore(self.db_path)
        self.audit_sink = SQLiteAuditSink(self.db_path)
        self.exporter = InMemorySpanExporter()
        self.trace_sink = OpenTelemetryTraceSink(exporter=self.exporter)
        self.model = FakeModel()
        self.tools = JSONFileProcurementTools(DATA_DIR)
        self.evidence_provider = ChromaEvidenceProvider(
            DATA_DIR / "knowledge_documents.json",
            top_k=5,
            min_similarity=0.1,
        )
        self.service = self.build_service()
        self.addCleanup(self._close_resources)

    def _close_resources(self) -> None:
        self.audit_sink.close()
        self.task_store.close()
        self.trace_sink.shutdown()

    def build_service(
        self,
        *,
        model: Any | None = None,
        tools: Any | None = None,
        max_total_tokens: int | None = None,
        model_costs: dict[str, tuple[float, float]] | None = None,
        pricing_rules: dict[str, dict[str, Any]] | None = None,
        max_steps: int = 12,
        capture_otel_content: bool = True,
    ) -> AnalysisService:
        return AnalysisService(
            model_alias="procurement-analysis",
            model=model if model is not None else self.model,
            tools=tools if tools is not None else self.tools,
            evidence_provider=self.evidence_provider,
            task_store=self.task_store,
            audit_sink=self.audit_sink,
            trace_sink=self.trace_sink,
            max_total_tokens=max_total_tokens,
            model_costs=model_costs,
            pricing_rules=pricing_rules,
            max_steps=max_steps,
            capture_otel_content=capture_otel_content,
            checkpointer=InMemorySaver(),
        )

    def exception_payload(self) -> dict[str, Any]:
        return json.loads(EXCEPTION_PATH.read_text(encoding="utf-8"))

    def finished_spans(self) -> list[Any]:
        return list(self.exporter.get_finished_spans())

    def span_names(self) -> list[str]:
        return [span.name for span in self.finished_spans()]

    def audit_event_types(self, task_id: str) -> list[str]:
        return [
            event.event_type for event in self.audit_sink.list_events(task_id)
        ]
