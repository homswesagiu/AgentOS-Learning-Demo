"""只读 MCP 工具网关客户端；不暴露写回或审批工具。"""

from __future__ import annotations

import json
from contextlib import nullcontext
from typing import Any

import anyio
from mcp import ClientSession
from mcp.client.sse import sse_client
from pydantic import ValidationError

from agentos.domain.contracts import (
    BudgetSnapshot,
    ContractSnapshot,
    InventorySnapshot,
)
from agentos.errors import (
    ToolDataInvalidError,
    ToolUnavailableError,
)
from agentos.ports import TraceSink

_ORIGINAL_RESPONSE_MARKER = "## Original Response"


class McpProcurementToolGateway:
    """调用 Higress MCP Server 暴露的只读采购工具。

    应用保持与本地 JSON 适配器相同的 ``ProcurementToolGateway`` 契约。
    每个方法通过 SSE 打开短生命周期 MCP 会话，初始化协议、调用一个工具，
    然后关闭会话。
    """

    def __init__(
        self,
        server_url: str,
        *,
        timeout_seconds: float = 20.0,
        trace_sink: TraceSink | None = None,
        capture_content: bool = True,
    ) -> None:
        """初始化 MCP 客户端和 trace 选项。"""
        self._server_url = server_url
        self._timeout_seconds = timeout_seconds
        self._trace_sink = trace_sink
        self._capture_content = capture_content

    def inventory(self, material_id: str) -> InventorySnapshot:
        """通过 MCP 调用库存工具。"""
        return self._validate(
            InventorySnapshot,
            self._call_tool("inventory", {"material_id": material_id}),
        )

    def contract(self, material_id: str) -> ContractSnapshot:
        """通过 MCP 调用合同工具。"""
        return self._validate(
            ContractSnapshot,
            self._call_tool("contract", {"material_id": material_id}),
        )

    def budget(self, material_id: str) -> BudgetSnapshot:
        """通过 MCP 调用预算工具。"""
        return self._validate(
            BudgetSnapshot,
            self._call_tool("budget", {"material_id": material_id}),
        )

    def list_tools(self) -> list[str]:
        """列出 MCP 工具。"""
        context = (
            self._trace_sink.span(
                "mcp.tools.list",
                {
                    "mcp.server_url": self._server_url,
                    "langfuse.observation.type": "tool",
                },
            )
            if self._trace_sink is not None
            else nullcontext(None)
        )
        with context as span:
            try:
                names = anyio.run(self._list_tools_async)
                if span is not None:
                    span.set_attribute("mcp.tools", names)
                return names
            except Exception as exc:
                if span is not None:
                    span.set_attribute("langfuse.observation.level", "ERROR")
                if isinstance(exc, ToolUnavailableError):
                    raise
                raise ToolUnavailableError(
                    "无法列出 MCP 工具",
                    details=[{"error_type": type(exc).__name__, "error": str(exc)}],
                ) from exc

    async def _list_tools_async(self) -> list[str]:
        """异步列出 MCP 工具。"""
        try:
            with anyio.fail_after(self._timeout_seconds):
                async with sse_client(
                    self._server_url,
                    timeout=self._timeout_seconds,
                    sse_read_timeout=self._timeout_seconds,
                ) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as session:
                        await session.initialize()
                        result = await session.list_tools()
                        return [tool.name for tool in result.tools]
        except Exception as exc:
            raise ToolUnavailableError(
                "MCP tools/list 调用失败",
                details=[{"error_type": type(exc).__name__, "error": str(exc)}],
            ) from exc

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """通过 MCP 调用指定工具。"""
        context = (
            self._trace_sink.span(
                "mcp.tools.call",
                {
                    "mcp.tool.name": name,
                    "mcp.server_url": self._server_url,
                    "langfuse.observation.type": "tool",
                    **(
                        {
                            "langfuse.observation.input": json.dumps(
                                arguments, ensure_ascii=False
                            )
                        }
                        if self._capture_content
                        else {}
                    ),
                },
            )
            if self._trace_sink is not None
            else nullcontext(None)
        )
        with context as span:
            try:
                text = anyio.run(self._call_tool_async, name, arguments)
            except ToolUnavailableError:
                if span is not None:
                    span.set_attribute("langfuse.observation.level", "ERROR")
                raise
            except Exception as exc:
                if span is not None:
                    span.set_attribute("langfuse.observation.level", "ERROR")
                raise ToolUnavailableError(
                    f"MCP 工具调用失败：{name}",
                    details=[{"tool": name, "error_type": type(exc).__name__, "error": str(exc)}],
                ) from exc
            try:
                payload = self._parse_response(text, name)
            except ToolDataInvalidError:
                if span is not None:
                    span.set_attribute("langfuse.observation.level", "ERROR")
                raise
            if span is not None and self._capture_content:
                span.set_attribute(
                    "langfuse.observation.output",
                    json.dumps(payload, ensure_ascii=False),
                )
            return payload

    async def _call_tool_async(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> str:
        """异步调用指定工具。"""
        try:
            with anyio.fail_after(self._timeout_seconds):
                async with sse_client(
                    self._server_url,
                    timeout=self._timeout_seconds,
                    sse_read_timeout=self._timeout_seconds,
                ) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as session:
                        await session.initialize()
                        result = await session.call_tool(name, arguments)
        except Exception as exc:
            raise ToolUnavailableError(
                f"MCP tools/call 调用失败：{name}",
                details=[
                    {
                        "tool": name,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    }
                ],
            ) from exc

        if result.is_error:
            raise ToolUnavailableError(
                f"MCP 工具返回错误：{name}",
                details=[{"tool": name, "content": self._content_text(result)}],
            )
        return self._content_text(result)

    @staticmethod
    def _content_text(result: Any) -> str:
        """提取 MCP 工具返回的文本内容。"""
        parts: list[str] = []
        for item in getattr(result, "content", []) or []:
            text = getattr(item, "text", None)
            if isinstance(text, str):
                parts.append(text)
        return "\n".join(parts)

    @staticmethod
    def _parse_response(text: str, tool_name: str) -> dict[str, Any]:
        """解析并校验工具返回的 JSON。"""
        candidate = text
        if _ORIGINAL_RESPONSE_MARKER in candidate:
            candidate = candidate.split(_ORIGINAL_RESPONSE_MARKER, 1)[1].strip()
        candidate = candidate.strip()
        if candidate.startswith("```"):
            lines = candidate.splitlines()
            if len(lines) >= 3 and lines[-1].strip() == "```":
                candidate = "\n".join(lines[1:-1]).strip()

        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            start = candidate.find("{")
            if start < 0:
                raise ToolDataInvalidError(
                    f"MCP 工具响应不是 JSON：{tool_name}",
                    details=[{"tool": tool_name, "preview": text[-500:]}],
                )
            try:
                payload, _ = json.JSONDecoder().raw_decode(candidate[start:])
            except json.JSONDecodeError as exc:
                raise ToolDataInvalidError(
                    f"MCP 工具响应 JSON 解析失败：{tool_name}",
                    details=[{"tool": tool_name, "error": exc.msg}],
                ) from exc

        if not isinstance(payload, dict):
            raise ToolDataInvalidError(
                f"MCP 工具响应不是对象：{tool_name}",
                details=[{"tool": tool_name}],
            )
        return payload

    @staticmethod
    def _validate(model: type[Any], payload: dict[str, Any]) -> Any:
        """用 Pydantic 模型校验工具响应。"""
        try:
            return model.model_validate(payload)
        except ValidationError as exc:
            raise ToolDataInvalidError(
                "MCP 工具响应不符合契约",
                details=[
                    {
                        "errors": exc.errors(
                            include_url=False,
                            include_context=False,
                            include_input=False,
                        )
                    }
                ],
            ) from exc
