"""FastAPI 只读工具端点；Higress 将该接口转换成 MCP。"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from agentos.domain.contracts import (
    BudgetSnapshot,
    ContractSnapshot,
    InventorySnapshot,
)
from agentos.errors import (
    ToolDataInvalidError,
    ToolDataMissingError,
    ToolError,
    ToolUnavailableError,
)
from agentos.ports import ProcurementToolGateway


def _error_body(exc: ToolError) -> dict[str, Any]:
    """构造 FastAPI 错误响应体。"""
    return {
        "error": {
            "code": exc.code,
            "message": exc.message,
            "details": exc.details,
        }
    }


def create_tool_app(
    tools: ProcurementToolGateway,
    *,
    public_base_url: str | None = None,
) -> FastAPI:
    """创建只读工具 FastAPI 应用。"""

    servers = (
        [{"url": public_base_url.rstrip("/")}]
        if public_base_url
        else None
    )
    app = FastAPI(
        title="AgentOS Procurement Tools",
        version="1.0.0",
        description="Read-only procurement snapshots for the AgentOS learning demo.",
        servers=servers,
    )
    # Higress 的 OpenAPI-to-MCP 转换器当前要求 OpenAPI 3.0。
    app.openapi_version = "3.0.3"

    @app.exception_handler(ToolDataMissingError)
    async def missing_tool_data(
        request: Request,
        exc: ToolDataMissingError,
    ) -> JSONResponse:
        """处理工具数据缺失错误。"""
        return JSONResponse(status_code=404, content=_error_body(exc))

    @app.exception_handler(ToolUnavailableError)
    async def unavailable_tool_data(
        request: Request,
        exc: ToolUnavailableError,
    ) -> JSONResponse:
        """处理工具数据不可用错误。"""
        return JSONResponse(status_code=503, content=_error_body(exc))

    @app.exception_handler(ToolDataInvalidError)
    async def invalid_tool_data(
        request: Request,
        exc: ToolDataInvalidError,
    ) -> JSONResponse:
        """处理工具数据非法错误。"""
        return JSONResponse(status_code=500, content=_error_body(exc))

    @app.get(
        "/tools/inventory",
        response_model=InventorySnapshot,
        operation_id="inventory",
        summary="查询库存快照",
    )
    def inventory(material_id: str) -> InventorySnapshot:
        """只读库存端点。"""
        return tools.inventory(material_id)

    @app.get(
        "/tools/contract",
        response_model=ContractSnapshot,
        operation_id="contract",
        summary="查询合同快照",
    )
    def contract(material_id: str) -> ContractSnapshot:
        """只读合同端点。"""
        return tools.contract(material_id)

    @app.get(
        "/tools/budget",
        response_model=BudgetSnapshot,
        operation_id="budget",
        summary="查询预算快照",
    )
    def budget(material_id: str) -> BudgetSnapshot:
        """只读预算端点。"""
        return tools.budget(material_id)

    @app.get("/health", include_in_schema=False)
    def health() -> dict[str, str]:
        """健康检查端点。"""
        return {"status": "ok"}

    return app
