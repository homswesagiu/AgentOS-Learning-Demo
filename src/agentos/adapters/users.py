"""本地 Demo 的服务端用户和角色查询。"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from agentos.domain.contracts import User
from agentos.errors import ConfigurationError


class JSONUserDirectory:
    """从本地 JSON 夹具加载的服务端角色表。"""

    def __init__(self, path: str | Path) -> None:
        """加载服务端用户角色表。"""
        self._path = Path(path)
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ConfigurationError(
                "用户角色表不存在",
                details=[{"users_path": str(self._path)}],
            ) from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigurationError(
                "无法读取用户角色表",
                details=[{"users_path": str(self._path), "error": str(exc)}],
            ) from exc

        if not isinstance(raw, list):
            raise ConfigurationError("用户角色表必须是 JSON 数组")

        self._users: dict[str, User] = {}
        for item in raw:
            try:
                user = User.model_validate(item)
            except ValidationError as exc:
                raise ConfigurationError(
                    "用户角色表校验失败",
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
            if user.user_id in self._users:
                raise ConfigurationError(
                    "用户角色表存在重复用户",
                    details=[{"user_id": user.user_id}],
                )
            self._users[user.user_id] = user

    def get_user(self, user_id: str) -> User | None:
        """按用户 ID 读取用户。"""
        return self._users.get(user_id)
