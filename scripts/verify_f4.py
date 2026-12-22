from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.pop("RUN_LIVE_HIGRESS", None)
os.environ.pop("RUN_LIVE_MCP", None)

TOOLS_PORT = 9000
TOOLS_URL = f"http://127.0.0.1:{TOOLS_PORT}"
MCP_URL = os.getenv("MCP_SERVER_URL", "http://localhost:8090/agentos-tools/sse")


def run_tests() -> bool:
    print("=== F1/F2/F3/F4 unit/integration tests ===")
    suite = unittest.defaultTestLoader.discover(
        str(ROOT / "tests"),
        top_level_dir=str(ROOT),
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return result.wasSuccessful()


def _tools_healthy() -> bool:
    try:
        response = httpx.get(f"{TOOLS_URL}/health", timeout=1.0)
        return response.status_code == 200
    except httpx.HTTPError:
        return False


def _start_tools() -> subprocess.Popen[bytes] | None:
    if _tools_healthy():
        print("tools service already running")
        return None
    log_path = ROOT / "var" / "f4-tool-service.log"
    log_file = log_path.open("ab")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "agentos",
            "serve-tools",
            "--host",
            "0.0.0.0",
            "--port",
            str(TOOLS_PORT),
            "--public-base-url",
            "http://host.docker.internal:9000",
        ],
        cwd=ROOT,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    for _ in range(40):
        if _tools_healthy():
            print("tools service started")
            return process
        if process.poll() is not None:
            break
        time.sleep(0.5)
    process.terminate()
    process.wait(timeout=10)
    log_file.close()
    tail = ""
    if log_path.is_file():
        tail = "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-15:])
    raise RuntimeError(
        "tools service did not become healthy; "
        f"interpreter={sys.executable}\n{tail}"
    )


def verify_tools_and_mcp() -> bool:
    from agentos.adapters.mcp_tools import McpProcurementToolGateway

    print("=== F4 FastAPI/OpenAPI and MCP tools/list + tools/call ===")
    spec = httpx.get(f"{TOOLS_URL}/openapi.json", timeout=5).json()
    if spec.get("openapi") != "3.0.3":
        print("unexpected OpenAPI version:", spec.get("openapi"))
        return False
    if set(spec.get("paths", {})) != {
        "/tools/inventory",
        "/tools/contract",
        "/tools/budget",
    }:
        print("unexpected OpenAPI paths:", sorted(spec.get("paths", {})))
        return False

    gateway = McpProcurementToolGateway(MCP_URL, timeout_seconds=20)
    names = set(gateway.list_tools())
    print("mcp tools/list:", sorted(names))
    if not {"inventory", "contract", "budget"}.issubset(names):
        return False

    inventory = gateway.inventory("MOTOR-42")
    contract = gateway.contract("MOTOR-42")
    budget = gateway.budget("MOTOR-42")
    print(
        "mcp tools/call:",
        {
            "available_qty": inventory.available_qty,
            "supplier": contract.supplier,
            "remaining_budget": budget.remaining_budget,
        },
    )
    return inventory.available_qty == 40 and budget.remaining_budget == 150000.0


if __name__ == "__main__":
    missing = [
        name
        for name in ("fastapi", "uvicorn", "mcp")
        if importlib.util.find_spec(name) is None
    ]
    if missing:
        raise SystemExit(
            "当前 Python 环境缺少 F4 依赖: "
            + ", ".join(missing)
            + f"\ninterpreter={sys.executable}\n"
            "请在该环境或项目 .venv 执行: python -m pip install -e \".[dev]\""
        )
    process = _start_tools()
    try:
        if not run_tests():
            raise SystemExit(1)
        if not verify_tools_and_mcp():
            raise SystemExit(1)
    finally:
        if process is not None:
            process.terminate()
            process.wait(timeout=10)
    print("F4 offline + MCP verification completed.")
