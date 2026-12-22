"""逻辑模型别名的运行时能力注册表。"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from agentos.domain.contracts import ModelProfile
from agentos.errors import ConfigurationError, ModelCapabilityError


class JSONModelProfileRegistry:
    """逻辑模型别名的运行时能力注册表。"""

    def __init__(self, path: str | Path) -> None:
        """加载并校验模型 profile 文件。"""
        self._path = Path(path)
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ConfigurationError(
                "模型能力清单不存在",
                details=[{"model_profiles_path": str(self._path)}],
            ) from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigurationError(
                "无法读取模型能力清单",
                details=[
                    {
                        "model_profiles_path": str(self._path),
                        "error": str(exc),
                    }
                ],
            ) from exc

        if not isinstance(raw, list):
            raise ConfigurationError("模型能力清单必须是 JSON 数组")

        self._profiles: dict[str, list[ModelProfile]] = {}
        seen: set[tuple[str, str]] = set()
        for item in raw:
            try:
                profile = ModelProfile.model_validate(item)
            except ValidationError as exc:
                raise ConfigurationError(
                    "模型能力清单校验失败",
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
            key = (profile.alias, profile.role)
            if key in seen:
                raise ConfigurationError(
                    "模型能力清单存在重复 alias/role",
                    details=[{"alias": profile.alias, "role": profile.role}],
                )
            seen.add(key)
            self._profiles.setdefault(profile.alias, []).append(profile)

    def profiles_for(self, alias: str) -> list[ModelProfile]:
        """返回别名对应的主/备用 profile。"""
        return list(self._profiles.get(alias, []))

    def models_for(self, alias: str) -> set[str]:
        """返回别名可用的实际模型名集合。"""
        return {profile.model for profile in self.profiles_for(alias)}

    def validate_alias(
        self,
        alias: str,
        *,
        required_capabilities: set[str],
        min_context_window: int,
        require_fallback: bool = True,
    ) -> list[ModelProfile]:
        """校验别名所需能力、上下文窗口和 fallback 约束。"""
        profiles = self.profiles_for(alias)
        primary = next(
            (profile for profile in profiles if profile.role == "primary"),
            None,
        )
        fallback = next(
            (profile for profile in profiles if profile.role == "fallback"),
            None,
        )

        issues: list[dict[str, object]] = []
        if primary is None:
            issues.append({"alias": alias, "issue": "primary_missing"})
        if fallback is None and require_fallback:
            issues.append({"alias": alias, "issue": "fallback_missing"})

        for profile in profiles:
            missing = sorted(required_capabilities - set(profile.capabilities))
            if missing:
                issues.append(
                    {
                        "alias": alias,
                        "role": profile.role,
                        "model": profile.model,
                        "issue": "capability_missing",
                        "missing_capabilities": missing,
                    }
                )
            if profile.context_window_tokens < min_context_window:
                issues.append(
                    {
                        "alias": alias,
                        "role": profile.role,
                        "model": profile.model,
                        "issue": "context_window_too_small",
                        "context_window_tokens": profile.context_window_tokens,
                        "required_context_window": min_context_window,
                    }
                )

        if (
            primary is not None
            and fallback is not None
            and primary.provider == fallback.provider
            and primary.model == fallback.model
        ):
            issues.append(
                {
                    "alias": alias,
                    "role": "fallback",
                    "issue": "fallback_not_distinct",
                    "provider": fallback.provider,
                    "model": fallback.model,
                }
            )

        if issues:
            raise ModelCapabilityError(
                "模型能力不满足当前任务要求",
                details=issues,
            )
        return profiles
