"""分析、受治理变更和工具服务流程的命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from agentos.adapters.persistence import SQLiteChangeStore, SQLiteTaskStore
from agentos.adapters.tools import JSONFileProcurementTools
from agentos.api.tool_service import create_tool_app
from agentos.api.ui_app import create_ui_app
from agentos.config import Settings
from agentos.domain.contracts import BusinessPatch
from agentos.errors import AgentOSError
from agentos.runtime import build_change_runtime, build_runtime


def _print_json(value: Any, *, stream: Any = None) -> None:
    """以格式化 JSON 输出。"""
    print(
        json.dumps(value, ensure_ascii=False, indent=2),
        file=sys.stdout if stream is None else stream,
    )


def _settings_with_overrides(args: Any) -> Settings:
    """将命令行参数覆盖到应用配置。"""
    settings = Settings()
    updates: dict[str, Any] = {}
    if getattr(args, "backend", None) is not None:
        updates["model_backend"] = args.backend
    if getattr(args, "model_alias", None) is not None:
        updates["model_alias"] = args.model_alias
    if getattr(args, "db_path", None) is not None:
        updates["agentos_db_path"] = Path(args.db_path)
    if getattr(args, "data_dir", None) is not None:
        updates["agentos_data_dir"] = Path(args.data_dir)
    if getattr(args, "tool_backend", None) is not None:
        updates["tool_backend"] = args.tool_backend
    if getattr(args, "mcp_server_url", None) is not None:
        updates["mcp_server_url"] = args.mcp_server_url
    if updates:
        settings = settings.model_copy(update=updates)
    return settings


def _add_common_options(parser: Any) -> None:
    """为命令行解析器添加公共参数。"""
    parser.add_argument(
        "--db-path",
        help="SQLite task/audit database path (default: from AGENTOS_DB_PATH / var/agentos.sqlite3).",
    )


def _run_command(args: Any) -> int:
    """执行只读分析命令。"""
    try:
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    except OSError as exc:
        _print_json(
            {"error": {"code": "INPUT_FILE_ERROR", "message": str(exc)}},
            stream=sys.stderr,
        )
        return 2
    except json.JSONDecodeError as exc:
        _print_json(
            {
                "error": {
                    "code": "INPUT_JSON_INVALID",
                    "message": f"输入文件不是合法 JSON: {exc.msg}",
                }
            },
            stream=sys.stderr,
        )
        return 2

    if not isinstance(payload, dict):
        _print_json(
            {
                "error": {
                    "code": "INPUT_TYPE_INVALID",
                    "message": "输入 JSON 必须是一个对象",
                }
            },
            stream=sys.stderr,
        )
        return 2

    settings = _settings_with_overrides(args)
    try:
        with build_runtime(settings) as runtime:
            result = runtime.service.run(
                payload,
                task_id=args.task_id,
                roles=args.role,
            )
    except AgentOSError as exc:
        _print_json(
            {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
            stream=sys.stderr,
        )
        return 2

    _print_json(result.model_dump(mode="json"))
    return 0 if result.status == "completed" else 1


def _error_payload(code: str, message: str, details: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """将异常转换为 JSON 错误输出。"""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or [],
        }
    }


def _change_exit_code(status: str) -> int:
    """根据变更状态返回进程退出码。"""
    return 0 if status in {"pending_approval", "queued", "succeeded"} else 1


def _parse_now(value: str | None) -> datetime | None:
    """解析精确到秒的当前时间参数。"""
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _submit_change_command(args: Any) -> int:
    """执行提交变更命令。"""
    settings = _settings_with_overrides(args)
    try:
        patch = BusinessPatch(
            purchase_request_id=args.purchase_request_id,
            new_quantity=args.new_quantity,
            expected_version=args.expected_version,
            reason=args.reason,
        )
    except ValidationError as exc:
        _print_json(
            _error_payload(
                "CHANGE_PATCH_INVALID",
                "变更请求参数不合法",
                [
                    {
                        "loc": ".".join(str(part) for part in item.get("loc", ())),
                        "msg": item.get("msg", ""),
                    }
                    for item in exc.errors(
                        include_url=False,
                        include_context=False,
                        include_input=False,
                    )
                ],
            ),
            stream=sys.stderr,
        )
        return 2

    try:
        with build_change_runtime(settings) as runtime:
            change = runtime.change_service.submit_change(
                args.task_id,
                patch,
                actor_id=args.actor,
            )
    except AgentOSError as exc:
        _print_json(
            _error_payload(exc.code, exc.message, exc.details),
            stream=sys.stderr,
        )
        return 2

    _print_json(change.model_dump(mode="json"))
    return _change_exit_code(change.status)


def _show_change_command(args: Any) -> int:
    """执行显示变更命令。"""
    settings = _settings_with_overrides(args)
    store = SQLiteChangeStore(settings.agentos_db_path)
    try:
        change = store.get_change(args.change_id)
    finally:
        store.close()
    if change is None:
        _print_json(
            _error_payload("CHANGE_NOT_FOUND", f"未找到变更单：{args.change_id}"),
            stream=sys.stderr,
        )
        return 2
    _print_json(change.model_dump(mode="json"))
    return 0


def _list_changes_command(args: Any) -> int:
    """执行列出变更命令。"""
    settings = _settings_with_overrides(args)
    store = SQLiteChangeStore(settings.agentos_db_path)
    try:
        changes = store.list_changes(args.status)
    finally:
        store.close()
    _print_json([item.model_dump(mode="json") for item in changes])
    return 0


def _decide_approval_command(args: Any) -> int:
    """执行审批或拒绝命令。"""
    settings = _settings_with_overrides(args)
    decision = "approve" if args.command == "approve-change" else "reject"
    try:
        with build_change_runtime(settings) as runtime:
            change = runtime.change_service.decide_approval(
                args.change_id,
                actor_id=args.actor,
                decision=decision,
                reason=args.reason,
            )
    except AgentOSError as exc:
        _print_json(
            _error_payload(exc.code, exc.message, exc.details),
            stream=sys.stderr,
        )
        return 2
    _print_json(change.model_dump(mode="json"))
    return _change_exit_code(change.status)


def _expire_approvals_command(args: Any) -> int:
    """执行过期审批命令。"""
    settings = _settings_with_overrides(args)
    try:
        now = _parse_now(args.now)
    except ValueError as exc:
        _print_json(
            _error_payload("INVALID_DATETIME", f"now 不是合法时间：{exc}"),
            stream=sys.stderr,
        )
        return 2
    try:
        with build_change_runtime(settings) as runtime:
            changes = runtime.change_service.expire_approvals(now=now)
    except AgentOSError as exc:
        _print_json(
            _error_payload(exc.code, exc.message, exc.details),
            stream=sys.stderr,
        )
        return 2
    _print_json([item.model_dump(mode="json") for item in changes])
    return 0


def _process_outbox_command(args: Any) -> int:
    """执行 Outbox 处理命令。"""
    settings = _settings_with_overrides(args)
    try:
        now = _parse_now(args.now)
    except ValueError as exc:
        _print_json(
            _error_payload("INVALID_DATETIME", f"now 不是合法时间：{exc}"),
            stream=sys.stderr,
        )
        return 2
    try:
        with build_change_runtime(settings) as runtime:
            changes = runtime.change_service.process_outbox(
                now=now,
                limit=args.limit,
            )
    except AgentOSError as exc:
        _print_json(
            _error_payload(exc.code, exc.message, exc.details),
            stream=sys.stderr,
        )
        return 2
    _print_json([item.model_dump(mode="json") for item in changes])
    if any(item.status in {"failed", "manual_review"} for item in changes):
        return 1
    return 0


def _serve_tools_command(args: Any) -> int:
    """启动 FastAPI 只读工具服务。"""
    settings = _settings_with_overrides(args)
    tools = JSONFileProcurementTools(settings.agentos_data_dir)
    app = create_tool_app(
        tools,
        public_base_url=args.public_base_url,
    )
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def _serve_ui_command(args: Any) -> int:
    """启动只读分析 UI 服务。"""
    settings = _settings_with_overrides(args)
    app = create_ui_app(settings)
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def _show_command(args: Any) -> int:
    """执行显示任务命令。"""
    settings = _settings_with_overrides(args)
    store = SQLiteTaskStore(settings.agentos_db_path)
    try:
        task = store.get(args.task_id)
    finally:
        store.close()

    if task is None:
        _print_json(
            {
                "error": {
                    "code": "TASK_NOT_FOUND",
                    "message": f"未找到任务：{args.task_id}",
                }
            },
            stream=sys.stderr,
        )
        return 2

    _print_json(task.model_dump(mode="json"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        prog="agentos",
        description="AgentOS 最小可靠实现 CLI（F1–F3：分析、证据与受控变更）",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="运行一次只读采购异常分析")
    run_parser.add_argument("--input", required=True, help="采购异常 JSON 文件")
    run_parser.add_argument(
        "--backend",
        choices=["fake", "higress"],
        help="模型后端；默认读取 MODEL_BACKEND",
    )
    run_parser.add_argument(
        "--model-alias",
        help="逻辑模型别名；默认读取 MODEL_ALIAS",
    )
    run_parser.add_argument("--task-id", help="可选任务 ID；默认自动生成")
    run_parser.add_argument(
        "--role",
        action="append",
        help="调用者角色，可重复；默认 procurement_user",
    )
    run_parser.add_argument(
        "--data-dir",
        help="fake 工具数据目录；默认读取 AGENTOS_DATA_DIR",
    )
    run_parser.add_argument(
        "--tool-backend",
        choices=["local", "mcp"],
        help="工具后端：本地 JSON 或 Higress MCP；默认读取 TOOL_BACKEND",
    )
    run_parser.add_argument(
        "--mcp-server-url",
        help="MCP SSE 地址；默认读取 MCP_SERVER_URL",
    )
    _add_common_options(run_parser)
    run_parser.set_defaults(func=_run_command)

    show_parser = subparsers.add_parser("show", help="读取已持久化任务状态")
    show_parser.add_argument("--task-id", required=True, help="任务 ID")
    _add_common_options(show_parser)
    show_parser.set_defaults(func=_show_command)

    submit_parser = subparsers.add_parser(
        "submit-change", help="基于已完成的采购建议提交受控变更单"
    )
    submit_parser.add_argument("--task-id", required=True, help="已完成的 F1 任务 ID")
    submit_parser.add_argument(
        "--purchase-request-id", required=True, help="目标采购申请 ID"
    )
    submit_parser.add_argument("--new-quantity", type=int, required=True, help="目标数量")
    submit_parser.add_argument(
        "--expected-version", type=int, required=True, help="目标采购申请当前版本"
    )
    submit_parser.add_argument("--reason", required=True, help="业务变更理由")
    submit_parser.add_argument("--actor", required=True, help="服务端用户 ID")
    _add_common_options(submit_parser)
    submit_parser.set_defaults(func=_submit_change_command)

    approve_parser = subparsers.add_parser(
        "approve-change", help="审批通过待审批变更单"
    )
    approve_parser.add_argument("--change-id", required=True, help="变更单 ID")
    approve_parser.add_argument("--actor", required=True, help="服务端审批人用户 ID")
    approve_parser.add_argument("--reason", required=True, help="审批意见")
    _add_common_options(approve_parser)
    approve_parser.set_defaults(func=_decide_approval_command)

    reject_parser = subparsers.add_parser(
        "reject-change", help="拒绝待审批变更单"
    )
    reject_parser.add_argument("--change-id", required=True, help="变更单 ID")
    reject_parser.add_argument("--actor", required=True, help="服务端审批人用户 ID")
    reject_parser.add_argument("--reason", required=True, help="拒绝理由")
    _add_common_options(reject_parser)
    reject_parser.set_defaults(func=_decide_approval_command)

    expire_parser = subparsers.add_parser(
        "expire-approvals", help="处理已超过截止时间的待审批变更"
    )
    expire_parser.add_argument("--now", help="可选 ISO 时间；默认当前 UTC 时间")
    _add_common_options(expire_parser)
    expire_parser.set_defaults(func=_expire_approvals_command)

    outbox_parser = subparsers.add_parser(
        "process-outbox", help="处理到期 Outbox 写回任务"
    )
    outbox_parser.add_argument("--now", help="可选 ISO 时间；默认当前 UTC 时间")
    outbox_parser.add_argument("--limit", type=int, help="本次最多处理的条数")
    _add_common_options(outbox_parser)
    outbox_parser.set_defaults(func=_process_outbox_command)

    show_change_parser = subparsers.add_parser(
        "show-change", help="读取变更单状态"
    )
    show_change_parser.add_argument("--change-id", required=True, help="变更单 ID")
    _add_common_options(show_change_parser)
    show_change_parser.set_defaults(func=_show_change_command)

    list_changes_parser = subparsers.add_parser(
        "list-changes", help="列出变更单，可按状态过滤"
    )
    list_changes_parser.add_argument("--status", help="变更单状态过滤")
    _add_common_options(list_changes_parser)
    list_changes_parser.set_defaults(func=_list_changes_command)

    serve_tools_parser = subparsers.add_parser(
        "serve-tools", help="启动只读采购工具的 FastAPI/OpenAPI 服务"
    )
    serve_tools_parser.add_argument("--host", default="127.0.0.1", help="监听地址")
    serve_tools_parser.add_argument("--port", type=int, default=9000, help="监听端口")
    serve_tools_parser.add_argument(
        "--public-base-url",
        help="写入 OpenAPI servers 的公开基地址，例如 http://host.docker.internal:9000",
    )
    serve_tools_parser.add_argument(
        "--data-dir",
        help="fake 工具数据目录；默认读取 AGENTOS_DATA_DIR",
    )
    serve_tools_parser.set_defaults(func=_serve_tools_command)

    serve_ui_parser = subparsers.add_parser(
        "serve-ui", help="启动只读分析过程展示 UI"
    )
    serve_ui_parser.add_argument("--host", default="127.0.0.1", help="监听地址")
    serve_ui_parser.add_argument("--port", type=int, default=9100, help="监听端口")
    _add_common_options(serve_ui_parser)
    serve_ui_parser.set_defaults(func=_serve_ui_command)

    return parser


def main(argv: list[str] | None = None) -> int:
    """命令行主入口。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
