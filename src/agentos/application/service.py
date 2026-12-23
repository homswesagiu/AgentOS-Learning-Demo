"""执行一次只读分析任务的用例入口。"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver

from agentos.application.graph import AnalysisState, build_analysis_graph
from agentos.application.run_events import RunEvent, RunEventSink
from agentos.domain.contracts import (
    AnalysisResult,
    ErrorInfo,
    PurchaseSuggestion,
    TaskRecord,
)
from agentos.ports import (
    AuditEvent,
    AuditSink,
    EvidenceProvider,
    ModelGateway,
    ProcurementToolGateway,
    TaskStore,
    TraceSink,
)


class AnalysisService:
    """只读分析的用例服务。"""

    def __init__(
        self,
        *,
        model_alias: str,
        model: ModelGateway,
        tools: ProcurementToolGateway,
        evidence_provider: EvidenceProvider,
        task_store: TaskStore,
        audit_sink: AuditSink,
        trace_sink: TraceSink,
        max_total_tokens: int | None = None,
        model_costs: Mapping[str, tuple[float, float]] | None = None,
        pricing_rules: Mapping[str, Mapping[str, Any]] | None = None,
        max_steps: int = 12,
        capture_otel_content: bool = True,
        run_event_sink: RunEventSink | None = None,
        checkpointer: Any | None = None,
    ) -> None:
        """初始化依赖并编译分析状态图。"""
        self._model_alias = model_alias
        self._task_store = task_store
        self._audit_sink = audit_sink
        self._trace_sink = trace_sink
        self._max_steps = max_steps
        self._capture_otel_content = capture_otel_content
        self._run_event_sink = run_event_sink
        self._graph = build_analysis_graph(
            model=model,
            tools=tools,
            evidence_provider=evidence_provider,
            audit_sink=audit_sink,
            trace_sink=trace_sink,
            model_alias=model_alias,
            max_total_tokens=max_total_tokens,
            model_costs=model_costs,
            pricing_rules=pricing_rules,
            capture_otel_content=capture_otel_content,
            run_event_sink=run_event_sink,
            checkpointer=checkpointer if checkpointer is not None else InMemorySaver(),
        )

    @property
    def graph(self) -> Any:
        """返回编译后的分析图，供 Studio 或调试入口读取。"""
        return self._graph

    def get_task(self, task_id: str) -> TaskRecord | None:
        """从任务存储读取任务记录。"""
        return self._task_store.get(task_id)

    def run(
        self,
        exception_payload: Mapping[str, Any],
        *,
        task_id: str | None = None,
        roles: Iterable[str] | None = None,
    ) -> AnalysisResult:
        """执行一次分析并返回带任务和 trace 信息的结果。"""

        if not isinstance(exception_payload, Mapping):
            raise TypeError("exception_payload must be a mapping")

        started = time.perf_counter()
        task_id = task_id or f"task-{uuid4().hex}"
        payload = dict(exception_payload)
        caller_roles = sorted(set(roles or ("procurement_user",)))

        trace_attributes: dict[str, Any] = {
            "task_id": task_id,
            "model.alias": self._model_alias,
            "langfuse.trace.name": "procurement_analysis",
            "langfuse.session.id": task_id,
            "langfuse.observation.type": "agent",
            "langfuse.trace.metadata.caller_roles": ",".join(caller_roles),
        }
        if self._capture_otel_content:
            trace_attributes["langfuse.observation.input"] = json.dumps(
                payload, ensure_ascii=False, default=str
            )
        with self._trace_sink.span(
            "procurement_analysis",
            trace_attributes,
        ) as span:
            trace_id = self._trace_sink.current_trace_id()
            now = datetime.now(timezone.utc)
            running_record = TaskRecord(
                task_id=task_id,
                trace_id=trace_id,
                status="running",
                input_payload=payload,
                created_at=now,
                updated_at=now,
            )
            self._task_store.save(running_record)
            self._audit_sink.record(
                AuditEvent(
                    trace_id=trace_id,
                    task_id=task_id,
                    event_type="task_received",
                    payload={
                        "model_alias": self._model_alias,
                        "exception_id": payload.get("exception_id"),
                        "caller_roles": caller_roles,
                    },
                )
            )
            if self._run_event_sink is not None:
                self._run_event_sink.record(
                    RunEvent(
                        task_id=task_id,
                        trace_id=trace_id,
                        step="task_received",
                        label="接收输入",
                        status="completed",
                        function="service.py::AnalysisService.run",
                        input=payload if self._capture_otel_content else None,
                    )
                )

            initial_state: AnalysisState = {
                "task_id": task_id,
                "trace_id": trace_id,
                "exception_raw": payload,
                "caller_roles": caller_roles,
                "status": "running",
                "errors": [],
                "warnings": [],
            }
            final_state = self._graph.invoke(
                initial_state,
                config={
                    "configurable": {"thread_id": task_id},
                    "recursion_limit": self._max_steps,
                },
            )

            final_record = self._build_final_record(
                task_id=task_id,
                trace_id=trace_id,
                input_payload=payload,
                created_at=now,
                final_state=final_state,
            )
            self._task_store.save(final_record)

            event_type = (
                "task_completed"
                if final_record.status == "completed"
                else "task_failed"
            )
            self._audit_sink.record(
                AuditEvent(
                    trace_id=trace_id,
                    task_id=task_id,
                    event_type=event_type,
                    payload={
                        "status": final_record.status,
                        "suggestion_id": (
                            final_record.suggestion.suggestion_id
                            if final_record.suggestion is not None
                            else None
                        ),
                        "error_codes": [error.code for error in final_record.errors],
                    },
                )
            )
            span.set_attribute("analysis.status", final_record.status)
            result = final_record.to_result()
            if self._capture_otel_content:
                span.set_attribute(
                    "langfuse.observation.output",
                    json.dumps(
                        result.model_dump(mode="json"),
                        ensure_ascii=False,
                        default=str,
                    ),
                )
            if final_record.status != "completed":
                span.set_attribute("langfuse.observation.level", "ERROR")
            if self._run_event_sink is not None:
                self._run_event_sink.record(
                    RunEvent(
                        task_id=task_id,
                        trace_id=trace_id,
                        step="task_finalized",
                        label="保存并结束",
                        status="completed"
                        if final_record.status == "completed"
                        else "failed",
                        function="service.py::AnalysisService.run",
                        duration_ms=round((time.perf_counter() - started) * 1000),
                        input=None,
                        output=(
                            result.model_dump(mode="json")
                            if self._capture_otel_content
                            else {
                                "status": result.status,
                                "error_codes": [error.code for error in result.errors],
                            }
                        ),
                        error=(
                            final_record.errors[0].model_dump(mode="json")
                            if final_record.errors
                            else None
                        ),
                    )
                )
            return result

    @staticmethod
    def _build_final_record(
        *,
        task_id: str,
        trace_id: str,
        input_payload: dict[str, Any],
        created_at: datetime,
        final_state: Mapping[str, Any],
    ) -> TaskRecord:
        """将图状态和异常转换为任务结果并持久化。"""
        raw_status = final_state.get("status", "failed")
        status = raw_status if raw_status in ("completed", "failed") else "failed"
        errors = [
            ErrorInfo.model_validate(item)
            for item in final_state.get("errors", [])
        ]
        warnings = list(final_state.get("warnings") or [])

        suggestion: PurchaseSuggestion | None = None
        if status == "completed":
            raw_suggestion = final_state.get("suggestion")
            try:
                suggestion = PurchaseSuggestion.model_validate(raw_suggestion)
            except Exception:
                status = "failed"
                errors.append(
                    ErrorInfo(
                        code="INVALID_STATE",
                        message="任务标记为完成，但缺少合法采购建议",
                    )
                )
                suggestion = None
        else:
            errors = errors or [
                ErrorInfo(
                    code="INTERNAL_ERROR",
                    message="任务未产生明确的失败原因",
                )
            ]

        return TaskRecord(
            task_id=task_id,
            trace_id=trace_id,
            status=status,  # type: ignore[arg-type]
            input_payload=input_payload,
            suggestion=suggestion,
            errors=errors,
            warnings=warnings,
            created_at=created_at,
            updated_at=datetime.now(timezone.utc),
        )
