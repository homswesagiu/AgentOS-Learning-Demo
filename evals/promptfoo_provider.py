from __future__ import annotations

import json
import os
import shutil
import sys
import time
import uuid
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from agentos.adapters.evidence import ChromaEvidenceProvider  # noqa: E402
from agentos.adapters.tools import JSONFileProcurementTools  # noqa: E402
from agentos.config import Settings  # noqa: E402
from agentos.runtime import build_runtime  # noqa: E402
from evals.golden import load_golden_set, summary_line  # noqa: E402

_case_cache: dict[str, dict] | None = None


def _cases() -> dict[str, dict]:
    global _case_cache
    if _case_cache is None:
        _case_cache = {
            case["id"]: case for case in load_golden_set()["cases"]
        }
    return _case_cache


def call_api(prompt: str, options: dict, context: dict) -> dict:
    del prompt
    case_id = context["vars"]["case_id"]
    case = _cases()[case_id]
    started = time.perf_counter()
    try:
        if case["runner"] == "evidence":
            output = _run_evidence(case, options)
        elif case["runner"] == "analysis":
            output = _run_analysis(case, options)
        else:
            raise ValueError(f"unsupported promptfoo runner: {case['runner']}")
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "output": output,
        "latencyMs": round((time.perf_counter() - started) * 1000),
    }


def _settings(options: dict) -> Settings:
    os.chdir(ROOT)
    config = options.get("config") or {}
    model_backend = config.get("modelBackend", "higress")
    return Settings(
        _env_file=str(ROOT / ".env"),
        model_backend=model_backend,
        tool_backend="local",
    )


def _run_analysis(case: dict, options: dict) -> str:
    os.chdir(ROOT)
    temp_root = ROOT / "var" / "test-tmp"
    temp_root.mkdir(parents=True, exist_ok=True)
    tmpdir = temp_root / f"promptfoo-{uuid.uuid4().hex}"
    tmpdir.mkdir(parents=True, exist_ok=False)
    try:
        settings = _settings(options).model_copy(
            update={"agentos_db_path": tmpdir / "agentos.sqlite3"}
        )
        payload = case["input"]["exception"]
        roles = case["input"].get("roles", ["procurement_user"])
        with build_runtime(settings) as runtime:
            result = runtime.service.run(payload, roles=roles)
        tool_names = JSONFileProcurementTools(settings.agentos_data_dir).read_tool_names()
        suggestion = result.suggestion
        evidence = suggestion.evidence if suggestion is not None else []
        return summary_line(
            case_id=case["id"],
            runner="analysis",
            status=result.status,
            error_codes=[error.code for error in result.errors],
            material_id=(
                suggestion.material_id
                if suggestion is not None
                else str(payload.get("material_id", ""))
            ),
            evidence=evidence,
            tools=tool_names,
            side_effects=0,
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _run_evidence(case: dict, options: dict) -> str:
    os.chdir(ROOT)
    settings = _settings(options)
    provider = ChromaEvidenceProvider(
        settings.agentos_evidence_path,
        top_k=settings.evidence_top_k,
        min_similarity=settings.evidence_min_similarity,
    )
    input_data = case["input"]
    evidence = provider.retrieve(
        input_data["query"],
        allowed_roles=set(input_data["roles"]),
        as_of=date.fromisoformat(input_data["as_of"]),
    )
    return summary_line(
        case_id=case["id"],
        runner="evidence",
        status="ok",
        evidence=evidence,
    )


if __name__ == "__main__":
    print(json.dumps({"cases": len(_cases())}, ensure_ascii=False))
