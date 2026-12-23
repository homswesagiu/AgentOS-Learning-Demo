"""可选的运行事件收集：供 UI 展示分析过程，不保存到业务审计。"""

from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

RunEventStatus = Literal["completed", "failed"]


class RunEvent(BaseModel):
    """一次分析运行中某个步骤的事件快照。"""

    task_id: str
    trace_id: str
    step: str
    label: str
    status: RunEventStatus
    function: str
    at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    duration_ms: int | None = None
    input: Any | None = None
    output: Any | None = None
    error: dict[str, Any] | None = None


class RunEventSink(Protocol):
    """接收 UI 运行事件的端口。"""

    def record(self, event: RunEvent) -> None:
        """记录一个步骤事件。"""


class InMemoryRunEventCollector:
    """线程安全的内存事件收集器；只用于当前 UI 运行。"""

    def __init__(self) -> None:
        """初始化空事件列表和线程锁。"""
        self._events: list[RunEvent] = []
        self._lock = Lock()

    def record(self, event: RunEvent) -> None:
        """追加一个运行事件。"""
        with self._lock:
            self._events.append(event)

    def events(self) -> list[RunEvent]:
        """返回当前已收集事件的副本。"""
        with self._lock:
            return list(self._events)
