from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_SET_PATH = Path(__file__).resolve().parent / "golden_set.v1.json"


def load_golden_set(path: str | Path | None = None) -> dict[str, Any]:
    target = Path(path) if path is not None else GOLDEN_SET_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def promptfoo_cases(golden: dict[str, Any]) -> list[dict[str, Any]]:
    return [case for case in golden["cases"] if case.get("promptfoo")]


def promptfoo_tests(golden: dict[str, Any]) -> list[dict[str, Any]]:
    tests: list[dict[str, Any]] = []
    for case in promptfoo_cases(golden):
        tests.append(
            {
                "description": f"{case['id']} {case['title']}",
                "vars": {"case_id": case["id"]},
                "assert": summary_assertions(case["expected"]),
            }
        )
    return tests


def summary_assertions(expected: dict[str, Any]) -> list[dict[str, str]]:
    allowed = {
        "status",
        "error_codes",
        "material_id",
        "evidence_nonempty",
        "evidence_count",
        "side_effects",
        "tools",
        "doc_ids_include",
        "doc_versions_include",
    }
    unknown = set(expected) - allowed
    if unknown:
        raise ValueError(f"unsupported promptfoo expectation fields: {sorted(unknown)}")

    assertions: list[dict[str, str]] = []
    for key in ("status", "material_id"):
        if key in expected:
            assertions.append({"type": "contains", "value": f"{key}={expected[key]}"})
    if "error_codes" in expected:
        assertions.append(
            {
                "type": "contains",
                "value": "error_codes=" + ",".join(expected["error_codes"]),
            }
        )
    for key in ("evidence_nonempty", "evidence_count", "side_effects"):
        if key in expected:
            value = expected[key]
            if isinstance(value, bool):
                rendered = "true" if value else "false"
            else:
                rendered = str(value)
            assertions.append({"type": "contains", "value": f"{key}={rendered}"})
    if "tools" in expected:
        assertions.append(
            {
                "type": "contains",
                "value": "tools=" + ",".join(sorted(expected["tools"])),
            }
        )
    for raw in expected.get("doc_ids_include", []):
        assertions.append({"type": "contains", "value": str(raw)})
    for raw in expected.get("doc_versions_include", []):
        assertions.append({"type": "contains", "value": str(raw)})
    return assertions


def summary_line(
    *,
    case_id: str,
    runner: str,
    status: str,
    error_codes: Iterable[str] = (),
    material_id: str = "",
    evidence: Iterable[Any] = (),
    tools: Iterable[str] = (),
    side_effects: int = 0,
) -> str:
    evidence_list = list(evidence)
    doc_ids = sorted({str(item.doc_id) for item in evidence_list})
    doc_versions = sorted(
        {f"{item.doc_id}@{item.version}" for item in evidence_list}
    )
    evidence_count = len(evidence_list)
    fields = [
        f"case_id={case_id}",
        f"runner={runner}",
        f"status={status}",
        "error_codes=" + ",".join(sorted(str(code) for code in error_codes)),
        f"material_id={material_id}",
        f"evidence_count={evidence_count}",
        f"evidence_nonempty={'true' if evidence_count else 'false'}",
        "doc_ids=" + ",".join(doc_ids),
        "doc_versions=" + ",".join(doc_versions),
        "tools=" + ",".join(sorted(str(name) for name in tools)),
        f"side_effects={side_effects}",
    ]
    return ";".join(fields)
