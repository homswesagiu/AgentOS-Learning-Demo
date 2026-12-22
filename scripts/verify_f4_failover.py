from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
HIGRESS_DATA = Path(
    os.environ.get("HIGRESS_DATA_DIR", r"C:\Users\G5z7z\higress-data")
)
ROUTE_PATH = HIGRESS_DATA / "configmaps" / "ai-route-router-test1.yaml"
MAPPER_PATH = HIGRESS_DATA / "wasmplugins" / "model-mapper.internal.yaml"
INVALID_MODEL = "agentos-invalid-failover-test"


def _restart_higress() -> None:
    subprocess.run(
        ["docker", "restart", "higress-ai-gateway"],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def _wait_console(timeout_seconds: int = 60) -> None:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            response = httpx.get("http://127.0.0.1:8001/", timeout=2)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError("Higress console did not become ready")


def _chat_request() -> httpx.Response:
    from agentos.config import Settings

    settings = Settings()
    base_url = (settings.higress_base_url or "http://localhost:8090/v1").rstrip("/")
    api_key = (
        settings.higress_api_key.get_secret_value()
        if settings.higress_api_key is not None
        else "local-placeholder"
    )
    return httpx.post(
        f"{base_url}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": "procurement-analysis",
            "messages": [{"role": "user", "content": "只回复 OK"}],
            "temperature": 1.0,
        },
        timeout=40,
    )


def _wait_model(expected_model: str, timeout_seconds: int = 90) -> dict:
    last: str = ""
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            response = _chat_request()
        except httpx.HTTPError as exc:
            last = f"connection_error={type(exc).__name__}"
            time.sleep(2)
            continue
        last = f"status={response.status_code} body={response.text[:300]}"
        if response.status_code == 200:
            try:
                body = response.json()
            except ValueError:
                body = {}
            if body.get("model") == expected_model:
                return body
        time.sleep(2)
    raise RuntimeError(f"model {expected_model} did not become active: {last}")


def _install_primary_failure() -> tuple[str, str]:
    route_original = ROUTE_PATH.read_text(encoding="utf-8")
    mapper_original = MAPPER_PATH.read_text(encoding="utf-8")

    route_cm = yaml.safe_load(route_original)
    route = json.loads(route_cm["data"]["data"])
    route["upstreams"][0]["modelMapping"] = {"*": INVALID_MODEL}
    route_cm["data"]["data"] = json.dumps(route, ensure_ascii=False)
    ROUTE_PATH.write_text(
        yaml.safe_dump(route_cm, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    mapper = yaml.safe_load(mapper_original)
    for rule in mapper["spec"].get("matchRules", []):
        if (
            "ai-route-router-test1.internal" in (rule.get("ingress") or [])
            and "llm-DeepSeek-service-test1.internal.dns" in (rule.get("service") or [])
        ):
            rule["config"] = {"modelMapping": {"*": INVALID_MODEL}}
    MAPPER_PATH.write_text(
        yaml.safe_dump(mapper, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return route_original, mapper_original


def _restore(route_original: str, mapper_original: str) -> None:
    ROUTE_PATH.write_text(route_original, encoding="utf-8")
    MAPPER_PATH.write_text(mapper_original, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Controlled Higress failover test. It temporarily sends the primary "
            "model to an invalid model, verifies Kimi fallback, then restores config."
        )
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Required to actually modify Higress data and restart the container.",
    )
    args = parser.parse_args()
    if not args.confirm:
        print("Refusing to modify Higress without --confirm.")
        print("Run: python scripts/verify_f4_failover.py --confirm")
        return 2

    route_path = ROUTE_PATH
    mapper_path = MAPPER_PATH
    if not route_path.is_file() or not mapper_path.is_file():
        raise SystemExit("Higress route/model-mapper files not found")

    route_original, mapper_original = _install_primary_failure()
    try:
        _restart_higress()
        _wait_console()
        fallback = _wait_model("kimi-k3.1-pro")
        print("fallback_observed:", fallback.get("model"))
    finally:
        _restore(route_original, mapper_original)
        _restart_higress()
        _wait_console()

    primary = _wait_model("deepseek-flash")
    print("primary_restored:", primary.get("model"))
    print("F4 failover verification completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
