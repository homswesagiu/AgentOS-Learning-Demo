"""本地 AgentOS Run Lab：只读分析的 Web UI 和 JSON API。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from agentos.adapters.persistence import SQLiteAuditSink, SQLiteTaskStore
from agentos.application.input_extraction import (
    InputExtractionResult,
    InputExtractionService,
)
from agentos.application.narration import NarrationResult, NarrationService
from agentos.application.run_events import InMemoryRunEventCollector
from agentos.application.run_view import (
    AnalysisRunView,
    build_view_from_audit,
    build_view_from_events,
)
from agentos.config import Settings
from agentos.domain.contracts import StrictModel
from agentos.errors import AgentOSError
from agentos.runtime import build_runtime

PROJECT_ROOT = Path(__file__).resolve().parents[3]
GOLDEN_SET_PATH = PROJECT_ROOT / "evals" / "golden_set.v1.json"
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"

_SAMPLE_IDS = ("AN-001", "AN-002", "AN-006", "SEC-001")


class AnalysisRunRequest(StrictModel):
    """UI 发起一次只读分析时提交的参数。"""

    exception: dict[str, Any]
    roles: list[str] = Field(default_factory=lambda: ["procurement_user"])
    model_backend: Literal["fake", "higress"] | None = None
    include_content: bool = True


class SampleCase(StrictModel):
    """默认示例。"""

    id: str
    category: str
    title: str
    description: str
    exception: dict[str, Any]
    roles: list[str]
    expected: dict[str, Any]


class InputExtractionRequest(StrictModel):
    """自然语言输入抽取请求。"""

    text: str = Field(min_length=1)
    model_backend: Literal["fake", "higress"] | None = None


class NarrativeRequest(StrictModel):
    """自然语言摘要渲染请求。"""

    model_backend: Literal["fake", "higress"] | None = None


def _trace_url(settings: Settings, trace_id: str) -> str | None:
    """根据 Langfuse 配置构造 trace 链接。"""
    base = settings.langfuse_base()
    project = settings.langfuse_project()
    if not base or not project:
        return None
    return f"{base.rstrip('/')}/project/{project}/traces/{trace_id}"


def _load_samples() -> list[SampleCase]:
    """从 golden set 读取 UI 默认示例。"""
    if not GOLDEN_SET_PATH.exists():
        raise HTTPException(status_code=500, detail="golden set file is missing")
    payload = json.loads(GOLDEN_SET_PATH.read_text(encoding="utf-8"))
    cases = {case["id"]: case for case in payload.get("cases", [])}
    samples: list[SampleCase] = []
    for case_id in _SAMPLE_IDS:
        case = cases.get(case_id)
        if case is None:
            continue
        samples.append(
            SampleCase(
                id=case["id"],
                category=case.get("category", ""),
                title=case.get("title", case["id"]),
                description=case.get("description", ""),
                exception=case["input"]["exception"],
                roles=case["input"].get("roles", ["procurement_user"]),
                expected=case.get("expected", {}),
            )
        )
    return samples


def create_ui_app(settings: Settings | None = None) -> FastAPI:
    """创建 UI 应用；UI 服务和 MCP 工具服务刻意分开。"""

    base_settings = settings or Settings()
    app = FastAPI(
        title="AgentOS Run Lab",
        description="只读采购异常分析的过程展示页面",
        version="0.1.0",
    )
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        """返回 Run Lab 页面。"""
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/samples", response_model=list[SampleCase])
    def samples() -> list[SampleCase]:
        """返回默认示例列表。"""
        return _load_samples()

    @app.post("/api/analysis-runs", response_model=AnalysisRunView)
    def run_analysis(request: AnalysisRunRequest) -> AnalysisRunView:
        """运行一次只读分析并返回完整 UI 时间线。"""
        updates: dict[str, Any] = {
            "otel_capture_content": request.include_content,
        }
        if request.model_backend is not None:
            updates["model_backend"] = request.model_backend
        settings = base_settings.model_copy(update=updates)
        collector = InMemoryRunEventCollector()
        try:
            with build_runtime(settings, run_event_sink=collector) as runtime:
                result = runtime.service.run(
                    request.exception,
                    roles=request.roles,
                )
                audit_events = runtime.audit_sink.list_events(result.task_id)
        except AgentOSError as exc:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                },
            ) from exc
        return build_view_from_events(
            result=result,
            events=collector.events(),
            raw_exception=request.exception,
            audit_events=audit_events,
            trace_url=_trace_url(settings, result.trace_id),
        )

    @app.get("/api/analysis-runs/{task_id}", response_model=AnalysisRunView)
    def get_analysis_run(task_id: str) -> AnalysisRunView:
        """按 task_id 读取审计回退的基础时间线。"""
        task_store = SQLiteTaskStore(base_settings.agentos_db_path)
        audit_sink = SQLiteAuditSink(base_settings.agentos_db_path)
        try:
            task = task_store.get(task_id)
            if task is None:
                raise HTTPException(status_code=404, detail="analysis task not found")
            audit_events = audit_sink.list_events(task_id)
        finally:
            audit_sink.close()
            task_store.close()
        return build_view_from_audit(
            task=task,
            audit_events=audit_events,
            trace_url=_trace_url(base_settings, task.trace_id),
        )

    @app.post("/api/input-extractions", response_model=InputExtractionResult)
    def extract_input(request: InputExtractionRequest) -> InputExtractionResult:
        """把自然语言输入抽取成结构化字段草稿；需要 Higress 真实模型。"""
        updates: dict[str, Any] = {}
        if request.model_backend is not None:
            updates["model_backend"] = request.model_backend
        settings = base_settings.model_copy(update=updates)
        if settings.model_backend != "higress":
            raise HTTPException(
                status_code=400,
                detail="自然语言抽取需要 Higress 真实模型；FakeModel 不支持自然语言解析。",
            )
        try:
            with build_runtime(settings) as runtime:
                result = InputExtractionService(
                    model=runtime.model,
                    model_alias=settings.model_alias,
                    trace_sink=runtime.trace_sink,
                ).extract(request.text)
        except AgentOSError as exc:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                },
            ) from exc
        return result

    @app.post(
        "/api/analysis-runs/{task_id}/narrative",
        response_model=NarrationResult,
    )
    def render_narrative(
        task_id: str,
        request: NarrativeRequest,
    ) -> NarrationResult:
        """用 Higress 真实模型把已校验建议渲染为自然语言。"""
        updates: dict[str, Any] = {}
        if request.model_backend is not None:
            updates["model_backend"] = request.model_backend
        settings = base_settings.model_copy(update=updates)
        if settings.model_backend != "higress":
            raise HTTPException(
                status_code=400,
                detail="自然语言摘要需要 Higress 真实模型；FakeModel 不支持输出渲染。",
            )
        try:
            with build_runtime(settings) as runtime:
                task = runtime.task_store.get(task_id)
                if task is None:
                    raise HTTPException(
                        status_code=404,
                        detail="analysis task not found",
                    )
                result = NarrationService(
                    model=runtime.model,
                    model_alias=settings.model_alias,
                    trace_sink=runtime.trace_sink,
                ).render(task)
        except AgentOSError as exc:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                },
            ) from exc
        return result

    return app


__all__ = ["AnalysisRunRequest", "SampleCase", "create_ui_app"]
