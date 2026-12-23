"""将运行事件或审计事件投影成 UI 可读的分析时间线。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from agentos.application.run_events import RunEvent
from agentos.domain.contracts import AnalysisResult, StrictModel, TaskRecord
from agentos.ports import AuditEvent

RunStepStatus = Literal["completed", "failed", "skipped", "unknown"]

_STEP_SPECS: tuple[tuple[str, str, str], ...] = (
    (
        "task_received",
        "接收输入",
        "service.py::AnalysisService.run",
    ),
    (
        "validate_input",
        "校验输入",
        "graph.py::build_analysis_graph.<locals>.validate_input",
    ),
    (
        "gather_context",
        "读取工具数据",
        "graph.py::build_analysis_graph.<locals>.gather_context",
    ),
    (
        "retrieve_evidence",
        "检索证据",
        "graph.py::build_analysis_graph.<locals>.retrieve_evidence",
    ),
    (
        "model_requested",
        "构建模型请求",
        "graph.py::_build_messages",
    ),
    (
        "model_responded",
        "调用模型",
        "models.py::ModelGateway.complete",
    ),
    (
        "suggestion_validated",
        "校验建议",
        "graph.py::_parse_model_suggestion",
    ),
    (
        "task_finalized",
        "保存并结束",
        "service.py::AnalysisService.run",
    ),
)

_AUDIT_STEP_MAP = {
    "task_received": "task_received",
    "context_loaded": "gather_context",
    "evidence_retrieved": "retrieve_evidence",
    "suggestion_generated": "suggestion_validated",
    "task_completed": "task_finalized",
    "task_failed": "task_finalized",
}


class RunStepView(StrictModel):
    """UI 中的单个分析步骤。"""

    step: str
    label: str
    status: RunStepStatus
    function: str
    at: datetime | None = None
    duration_ms: int | None = None
    input: Any | None = None
    output: Any | None = None
    error: dict[str, Any] | None = None


class RunArtifacts(StrictModel):
    """分析过程中的关键中间数据，供 UI 折叠展示。"""

    raw_exception: Any | None = None
    validated_exception: Any | None = None
    inventory: Any | None = None
    contract: Any | None = None
    budget: Any | None = None
    evidence: Any | None = None
    model_request: Any | None = None
    model_response: Any | None = None
    suggestion: Any | None = None
    audit_events: list[dict[str, Any]] = Field(default_factory=list)


class AnalysisRunView(StrictModel):
    """一次分析运行的 UI 读模型。"""

    task_id: str
    trace_id: str
    status: str
    steps: list[RunStepView]
    result: AnalysisResult
    artifacts: RunArtifacts
    timeline_source: Literal["run_events", "audit_events"]
    trace_url: str | None = None


def _find_step_event(events: list[RunEvent], step: str) -> RunEvent | None:
    """找到某个步骤最后一次事件。"""
    matches = [event for event in events if event.step == step]
    return matches[-1] if matches else None


def _base_artifacts(result: AnalysisResult) -> RunArtifacts:
    """从分析结果构造基础 artifacts。"""
    suggestion = (
        result.suggestion.model_dump(mode="json")
        if result.suggestion is not None
        else None
    )
    return RunArtifacts(suggestion=suggestion)


def build_view_from_events(
    *,
    result: AnalysisResult,
    events: list[RunEvent],
    raw_exception: Any,
    audit_events: list[AuditEvent],
    trace_url: str | None = None,
) -> AnalysisRunView:
    """用当前运行收集到的事件构造完整时间线。"""

    steps: list[RunStepView] = []
    for step, label, default_function in _STEP_SPECS:
        event = _find_step_event(events, step)
        if event is None:
            steps.append(
                RunStepView(
                    step=step,
                    label=label,
                    status="skipped",
                    function=default_function,
                )
            )
            continue
        steps.append(
            RunStepView(
                step=step,
                label=label,
                status=event.status,
                function=event.function,
                at=event.at,
                duration_ms=event.duration_ms,
                input=event.input,
                output=event.output,
                error=event.error,
            )
        )

    validate_event = _find_step_event(events, "validate_input")
    gather_event = _find_step_event(events, "gather_context")
    retrieve_event = _find_step_event(events, "retrieve_evidence")
    request_event = _find_step_event(events, "model_requested")
    response_event = _find_step_event(events, "model_responded")
    suggestion_event = _find_step_event(events, "suggestion_validated")

    validate_output = validate_event.output if validate_event else None
    gather_output = gather_event.output if gather_event else None
    retrieve_output = retrieve_event.output if retrieve_event else None
    suggestion_output = suggestion_event.output if suggestion_event else None

    artifacts = _base_artifacts(result)
    artifacts = artifacts.model_copy(
        update={
            "raw_exception": raw_exception,
            "validated_exception": (
                validate_output.get("exception")
                if isinstance(validate_output, dict)
                else None
            ),
            "inventory": (
                gather_output.get("inventory")
                if isinstance(gather_output, dict)
                else None
            ),
            "contract": (
                gather_output.get("contract")
                if isinstance(gather_output, dict)
                else None
            ),
            "budget": (
                gather_output.get("budget")
                if isinstance(gather_output, dict)
                else None
            ),
            "evidence": (
                retrieve_output.get("evidence")
                if isinstance(retrieve_output, dict)
                else None
            ),
            "model_request": request_event.output if request_event else None,
            "model_response": response_event.output if response_event else None,
            "suggestion": (
                suggestion_output.get("suggestion")
                if isinstance(suggestion_output, dict)
                else result.suggestion.model_dump(mode="json")
                if result.suggestion is not None
                else None
            ),
            "audit_events": [
                item.model_dump(mode="json") for item in audit_events
            ],
        }
    )
    return AnalysisRunView(
        task_id=result.task_id,
        trace_id=result.trace_id,
        status=result.status,
        steps=steps,
        result=result,
        artifacts=artifacts,
        timeline_source="run_events",
        trace_url=trace_url,
    )


def build_view_from_audit(
    *,
    task: TaskRecord,
    audit_events: list[AuditEvent],
    trace_url: str | None = None,
) -> AnalysisRunView:
    """在事件已丢失时，用 TaskRecord + AuditEvent 构造基础时间线。"""

    result = task.to_result()
    by_step: dict[str, AuditEvent] = {}
    for event in audit_events:
        step = _AUDIT_STEP_MAP.get(event.event_type)
        if step is not None:
            by_step[step] = event

    steps: list[RunStepView] = []
    for step, label, default_function in _STEP_SPECS:
        event = by_step.get(step)
        if event is None:
            steps.append(
                RunStepView(
                    step=step,
                    label=label,
                    status="unknown",
                    function=default_function,
                )
            )
            continue
        status: RunStepStatus = (
            "failed"
            if event.event_type == "task_failed"
            else "completed"
        )
        error = (
            result.errors[0].model_dump(mode="json")
            if status == "failed" and result.errors
            else None
        )
        steps.append(
            RunStepView(
                step=step,
                label=label,
                status=status,
                function=default_function,
                at=event.created_at,
                output=event.payload,
                error=error,
            )
        )

    context_event = by_step.get("gather_context")
    context_payload = context_event.payload if context_event else {}
    artifacts = _base_artifacts(result)
    artifacts = artifacts.model_copy(
        update={
            "raw_exception": task.input_payload,
            "inventory": context_payload.get("inventory"),
            "contract": context_payload.get("contract"),
            "budget": context_payload.get("budget"),
            "evidence": (
                [item.model_dump(mode="json") for item in result.suggestion.evidence]
                if result.suggestion is not None
                else None
            ),
            "audit_events": [
                item.model_dump(mode="json") for item in audit_events
            ],
        }
    )
    return AnalysisRunView(
        task_id=task.task_id,
        trace_id=task.trace_id,
        status=result.status,
        steps=steps,
        result=result,
        artifacts=artifacts,
        timeline_source="audit_events",
        trace_url=trace_url,
    )
