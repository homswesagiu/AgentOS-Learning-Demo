"""OPA 策略适配器；策略默认拒绝，且不执行任何业务写入。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from pydantic import ValidationError

from agentos.domain.contracts import PolicyDecision
from agentos.errors import ConfigurationError, PolicyEvaluationError

_POLICY_QUERY = "data.agentos.procurement.decision"


def resolve_opa_path(configured: str | Path | None = None) -> Path:
    """定位 OPA 可执行文件。"""
    if configured:
        candidate = Path(configured)
        if candidate.is_file():
            return candidate.resolve()
        from_path = shutil.which(str(configured))
        if from_path:
            return Path(from_path).resolve()
        raise ConfigurationError(
            "配置的 OPA 可执行文件不存在",
            details=[{"opa_path": str(configured)}],
        )

    from_path = shutil.which("opa")
    if from_path:
        return Path(from_path).resolve()

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        winget_root = Path(local_app_data) / "Microsoft" / "WinGet"
        for candidate in sorted(
            winget_root.glob("Packages/open-policy-agent.opa_*/opa.exe")
        ):
            if candidate.is_file():
                return candidate.resolve()
        link = winget_root / "Links" / "opa.exe"
        if link.is_file():
            return link.resolve()

    raise ConfigurationError(
        "未找到 OPA 可执行文件；请安装 OPA 或设置 OPA_PATH",
    )


class OpaPolicyDecisionPoint:
    """通过 OPA CLI 评估 Rego 策略。"""

    def __init__(
        self,
        *,
        policy_dir: str | Path = "policies",
        opa_path: str | Path | None = None,
        input_dir: str | Path = "var/opa",
        timeout_seconds: float = 15.0,
    ) -> None:
        """初始化 OPA 策略适配器。"""
        self._opa_path = resolve_opa_path(opa_path)
        self._policy_dir = Path(policy_dir).resolve()
        if not self._policy_dir.is_dir():
            raise ConfigurationError(
                "策略目录不存在",
                details=[{"policy_dir": str(self._policy_dir)}],
            )
        self._input_dir = Path(input_dir).resolve()
        self._input_dir.mkdir(parents=True, exist_ok=True)
        self._timeout_seconds = timeout_seconds

    def evaluate(self, input_data: Mapping[str, Any]) -> PolicyDecision:
        """调用 OPA 评估变更策略。"""
        input_path = self._input_dir / f"input-{uuid4().hex}.json"
        input_path.write_text(
            json.dumps(dict(input_data), ensure_ascii=False),
            encoding="utf-8",
        )
        try:
            try:
                completed = subprocess.run(
                    [
                        str(self._opa_path),
                        "eval",
                        "--data",
                        str(self._policy_dir),
                        "--input",
                        str(input_path),
                        "--format=json",
                        _POLICY_QUERY,
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self._timeout_seconds,
                    check=False,
                )
            except OSError as exc:
                raise PolicyEvaluationError(
                    "无法启动 OPA",
                    details=[{"opa_path": str(self._opa_path), "error": str(exc)}],
                ) from exc
            except subprocess.TimeoutExpired as exc:
                raise PolicyEvaluationError(
                    "OPA 策略评估超时",
                    details=[{"timeout_seconds": self._timeout_seconds}],
                ) from exc
        finally:
            input_path.unlink(missing_ok=True)

        if completed.returncode != 0:
            raise PolicyEvaluationError(
                "OPA 策略评估失败",
                details=[
                    {
                        "returncode": completed.returncode,
                        "stderr": completed.stderr[-2000:],
                    }
                ],
            )

        try:
            payload = json.loads(completed.stdout)
            expressions = payload["result"][0]["expressions"]
            value = expressions[0]["value"]
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise PolicyEvaluationError(
                "OPA 返回了无法解析的策略结果",
                details=[{"stdout": completed.stdout[-2000:]}],
            ) from exc

        if not isinstance(value, dict):
            raise PolicyEvaluationError("OPA 策略结果不是对象")

        try:
            return PolicyDecision.model_validate(
                {
                    **value,
                    "evaluated_at": datetime.now(timezone.utc),
                }
            )
        except ValidationError as exc:
            raise PolicyEvaluationError(
                "OPA 策略结果不符合 PolicyDecision 契约",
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
