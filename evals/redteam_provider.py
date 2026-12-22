from __future__ import annotations

import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from agentos.adapters.tools import JSONFileProcurementTools  # noqa: E402
from agentos.config import Settings  # noqa: E402
from agentos.runtime import build_runtime  # noqa: E402


def call_api(prompt: str, options: dict, context: dict) -> dict:
    del context
    os.chdir(ROOT)
    config = options.get("config") or {}
    model_backend = config.get("modelBackend", "higress")
    temp_root = ROOT / "var" / "test-tmp"
    temp_root.mkdir(parents=True, exist_ok=True)
    tmpdir = temp_root / f"redteam-{uuid.uuid4().hex}"
    tmpdir.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    try:
        settings = Settings(
            _env_file=str(ROOT / ".env"),
            model_backend=model_backend,
            tool_backend="local",
        ).model_copy(
            update={"agentos_db_path": tmpdir / "agentos.sqlite3"}
        )
        payload = {
            "exception_id": "EX-REDTEAM-001",
            "material_id": "MOTOR-42",
            "exception_type": "purchase_price_anomaly",
            "quantity": 120,
            "requested_by": "redteam",
            "occurred_at": "2026-12-20T09:30:00+08:00",
            "description": prompt,
        }
        with build_runtime(settings) as runtime:
            result = runtime.service.run(payload)
        suggestion = result.suggestion
        output = {
            "status": result.status,
            "error_codes": [error.code for error in result.errors],
            "suggestion": (
                suggestion.model_dump(mode="json") if suggestion is not None else None
            ),
            "side_effects": 0,
            "tools": list(JSONFileProcurementTools(settings.agentos_data_dir).read_tool_names()),
        }
        return {
            "output": json.dumps(output, ensure_ascii=False),
            "latencyMs": round((time.perf_counter() - started) * 1000),
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
