"""由本地 JSON 文件提供的只读库存、合同和预算工具。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from agentos.domain.contracts import (
    BudgetSnapshot,
    ContractSnapshot,
    InventorySnapshot,
)
from agentos.errors import (
    ToolDataInvalidError,
    ToolDataMissingError,
    ToolUnavailableError,
)

T = TypeVar("T", bound=BaseModel)


class JSONFileProcurementTools:
    """由本地 JSON 夹具提供数据的只读采购工具。"""

    def __init__(self, data_dir: str | Path) -> None:
        """加载只读 JSON 数据目录。"""
        self._data_dir = Path(data_dir)
        self._inventory: dict[str, InventorySnapshot] | None = None
        self._contracts: dict[str, ContractSnapshot] | None = None
        self._budgets: dict[str, BudgetSnapshot] | None = None
        self._lock = threading.Lock()

    def inventory(self, material_id: str) -> InventorySnapshot:
        """读取库存快照。"""
        with self._lock:
            if self._inventory is None:
                self._inventory = self._load(
                    "inventory.json", InventorySnapshot
                )
            return self._find(self._inventory, material_id, "库存")

    def contract(self, material_id: str) -> ContractSnapshot:
        """读取合同快照。"""
        with self._lock:
            if self._contracts is None:
                self._contracts = self._load("contracts.json", ContractSnapshot)
            return self._find(self._contracts, material_id, "合同")

    def budget(self, material_id: str) -> BudgetSnapshot:
        """读取预算快照。"""
        with self._lock:
            if self._budgets is None:
                self._budgets = self._load("budgets.json", BudgetSnapshot)
            return self._find(self._budgets, material_id, "预算")

    def _load(self, filename: str, model: type[T]) -> dict[str, T]:
        """读取并校验 JSON 数据集。"""
        path = self._data_dir / filename
        try:
            raw_text = path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise ToolUnavailableError(
                f"工具数据文件不存在：{filename}",
                details=[{"tool_data_file": filename}],
            ) from exc
        except OSError as exc:
            raise ToolUnavailableError(
                f"无法读取工具数据文件：{filename}",
                details=[{"tool_data_file": filename}],
            ) from exc

        try:
            raw = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ToolDataInvalidError(
                f"工具数据文件不是合法 JSON：{filename}",
                details=[{"tool_data_file": filename, "error": exc.msg}],
            ) from exc

        if not isinstance(raw, list):
            raise ToolDataInvalidError(
                f"工具数据文件必须是 JSON 数组：{filename}",
                details=[{"tool_data_file": filename}],
            )

        records: dict[str, T] = {}
        for item in raw:
            try:
                snapshot = model.model_validate(item)
            except ValidationError as exc:
                raise ToolDataInvalidError(
                    f"工具数据校验失败：{filename}",
                    details=[
                        {
                            "tool_data_file": filename,
                            "errors": exc.errors(
                                include_url=False,
                                include_context=False,
                                include_input=False,
                            ),
                        }
                    ],
                ) from exc
            material_id = getattr(snapshot, "material_id", None)
            if not isinstance(material_id, str):
                raise ToolDataInvalidError(
                    f"工具数据缺少 material_id：{filename}",
                    details=[{"tool_data_file": filename}],
                )
            if material_id in records:
                raise ToolDataInvalidError(
                    f"工具数据存在重复物料：{filename}:{material_id}",
                    details=[{"tool_data_file": filename, "material_id": material_id}],
                )
            records[material_id] = snapshot
        return records

    @staticmethod
    def _find(records: dict[str, T], material_id: str, label: str) -> T:
        """按 material_id 查找记录。"""
        try:
            return records[material_id]
        except KeyError as exc:
            raise ToolDataMissingError(
                f"{label}数据中未找到物料：{material_id}",
                details=[{"material_id": material_id, "tool": label}],
            ) from exc

    def read_tool_names(self) -> tuple[str, ...]:
        """返回只读工具名称列表。"""

        return ("inventory", "contract", "budget")
