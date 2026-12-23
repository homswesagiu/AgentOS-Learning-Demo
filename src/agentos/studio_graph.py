"""LangGraph Studio 的只读分析图入口。"""

from __future__ import annotations

from typing import Any

from agentos.config import Settings
from agentos.runtime import Runtime, build_runtime

_runtime: Runtime | None = None


def analysis_graph() -> Any:
    """构建并返回供 LangGraph Studio 使用的只读分析图。"""
    global _runtime
    if _runtime is None:
        _runtime = build_runtime(Settings())
    return _runtime.service.graph


__all__ = ["analysis_graph"]
