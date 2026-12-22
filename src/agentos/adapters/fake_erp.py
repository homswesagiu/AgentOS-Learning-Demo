"""支持幂等写入及超时、部分成功、冲突注入的 fake ERP。"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from pydantic import ValidationError

from agentos.domain.contracts import (
    PurchaseRequestChange,
    PurchaseRequestSnapshot,
    WriteOutcome,
)
from agentos.errors import (
    PurchaseRequestNotFoundError,
    ToolDataInvalidError,
    ToolUnavailableError,
)


class FakeErpGateway:
    """SQLite 支撑的本地 fake 采购申请系统。

    适配器刻意保持确定性：检查目标采购申请版本、保存幂等写回结果，并能为
    F3 测试注入明确故障；它不连接真实 ERP。
    """

    def __init__(
        self,
        db_path: str | Path,
        initial_requests_path: str | Path,
        *,
        faults: Mapping[str, list[str]] | None = None,
    ) -> None:
        """初始化 fake ERP 并载入初始采购申请。"""
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(self._db_path),
            timeout=30.0,
            check_same_thread=False,
        )
        self._conn.execute("PRAGMA busy_timeout = 30000")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS purchase_requests (
                purchase_request_id TEXT PRIMARY KEY,
                material_id TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                unit_price REAL NOT NULL,
                version INTEGER NOT NULL,
                status TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS erp_writes (
                idempotency_key TEXT PRIMARY KEY,
                change_id TEXT NOT NULL,
                outcome_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()
        self._faults: dict[str, list[str]] = {
            key: list(mode) for key, mode in (faults or {}).items()
        }
        self._seed_initial_requests(Path(initial_requests_path))

    def _seed_initial_requests(self, path: Path) -> None:
        """写入初始采购申请快照。"""
        if self._conn.execute("SELECT COUNT(*) FROM purchase_requests").fetchone()[0]:
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ToolUnavailableError(
                "ERP 初始采购申请文件不存在",
                details=[{"erp_data_file": str(path)}],
            ) from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ToolDataInvalidError(
                "ERP 初始采购申请文件无法读取",
                details=[{"erp_data_file": str(path), "error": str(exc)}],
            ) from exc

        if not isinstance(raw, list):
            raise ToolDataInvalidError("ERP 初始采购申请必须是 JSON 数组")

        records: list[PurchaseRequestSnapshot] = []
        for item in raw:
            try:
                records.append(PurchaseRequestSnapshot.model_validate(item))
            except ValidationError as exc:
                raise ToolDataInvalidError(
                    "ERP 初始采购申请校验失败",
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

        with self._conn:
            for record in records:
                self._conn.execute(
                    """
                    INSERT INTO purchase_requests
                        (purchase_request_id, material_id, quantity, unit_price, version, status)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.purchase_request_id,
                        record.material_id,
                        record.quantity,
                        record.unit_price,
                        record.version,
                        record.status,
                    ),
                )

    def get_purchase_request(self, purchase_request_id: str) -> PurchaseRequestSnapshot:
        """读取采购申请当前状态。"""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT purchase_request_id, material_id, quantity, unit_price, version, status
                FROM purchase_requests
                WHERE purchase_request_id = ?
                """,
                (purchase_request_id,),
            ).fetchone()
        if row is None:
            raise PurchaseRequestNotFoundError(
                "采购申请不存在",
                details=[{"purchase_request_id": purchase_request_id}],
            )
        return PurchaseRequestSnapshot(
            purchase_request_id=row[0],
            material_id=row[1],
            quantity=row[2],
            unit_price=row[3],
            version=row[4],
            status=row[5],
        )

    def inject_fault(self, idempotency_key: str, mode: str) -> None:
        """为后续写回注入故障。"""
        self._faults.setdefault(idempotency_key, []).append(mode)

    def apply_change(
        self,
        change: PurchaseRequestChange,
        idempotency_key: str,
    ) -> WriteOutcome:
        """幂等应用数量变更并返回写回结果。"""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    "SELECT outcome_json FROM erp_writes WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if row is not None:
                    stored = WriteOutcome.model_validate_json(row[0])
                    self._conn.commit()
                    return stored.model_copy(update={"idempotent_replay": True})

                fault = self._next_fault(idempotency_key)
                if fault in {"retryable_failure", "permanent_failure", "conflict"}:
                    message = {
                        "retryable_failure": "模拟可重试的 ERP 写入失败",
                        "permanent_failure": "模拟永久性 ERP 写入失败",
                        "conflict": "模拟 ERP 并发修改冲突",
                    }[fault]
                    self._conn.rollback()
                    return WriteOutcome(status=fault, message=message)  # type: ignore[arg-type]

                request_row = self._conn.execute(
                    """
                    SELECT material_id, quantity, unit_price, version, status
                    FROM purchase_requests
                    WHERE purchase_request_id = ?
                    """,
                    (change.patch.purchase_request_id,),
                ).fetchone()
                if request_row is None:
                    self._conn.rollback()
                    raise PurchaseRequestNotFoundError(
                        "采购申请不存在",
                        details=[
                            {
                                "purchase_request_id": change.patch.purchase_request_id
                            }
                        ],
                    )

                material_id, _quantity, _unit_price, current_version, status = request_row
                if material_id != change.material_id:
                    self._conn.rollback()
                    return WriteOutcome(
                        status="conflict",
                        message="采购申请与变更单物料不一致",
                    )
                if status != "open":
                    self._conn.rollback()
                    return WriteOutcome(
                        status="conflict",
                        message="采购申请不是开放状态",
                    )
                if current_version != change.patch.expected_version:
                    self._conn.rollback()
                    return WriteOutcome(
                        status="conflict",
                        message="采购申请版本已变化",
                        erp_version=current_version,
                    )

                new_version = current_version + 1
                self._conn.execute(
                    """
                    UPDATE purchase_requests
                    SET quantity = ?, version = ?
                    WHERE purchase_request_id = ?
                    """,
                    (
                        change.patch.new_quantity,
                        new_version,
                        change.patch.purchase_request_id,
                    ),
                )

                external_ref = f"ERP-{change.change_id}-v{new_version}"
                if fault == "partial":
                    outcome = WriteOutcome(
                        status="partial",
                        message="ERP 已应用部分变更，需要人工复核",
                        external_ref=external_ref,
                        erp_version=new_version,
                    )
                    self._store_outcome(idempotency_key, change.change_id, outcome)
                    self._conn.commit()
                    return outcome

                if fault == "timed_out_after_commit":
                    outcome = WriteOutcome(
                        status="succeeded",
                        message="ERP 已提交成功",
                        external_ref=external_ref,
                        erp_version=new_version,
                    )
                    self._store_outcome(idempotency_key, change.change_id, outcome)
                    self._conn.commit()
                    return WriteOutcome(
                        status="timed_out",
                        message="模拟 ERP 响应超时，但写入可能已生效",
                        external_ref=external_ref,
                        erp_version=new_version,
                    )

                outcome = WriteOutcome(
                    status="succeeded",
                    message="ERP 已提交成功",
                    external_ref=external_ref,
                    erp_version=new_version,
                )
                self._store_outcome(idempotency_key, change.change_id, outcome)
                self._conn.commit()
                return outcome
            except Exception:
                self._conn.rollback()
                raise

    def _next_fault(self, idempotency_key: str) -> str | None:
        """取出下一个注入故障。"""
        modes = self._faults.get(idempotency_key)
        if not modes:
            return None
        mode = modes.pop(0)
        if not modes:
            self._faults.pop(idempotency_key, None)
        return mode

    def _store_outcome(
        self,
        idempotency_key: str,
        change_id: str,
        outcome: WriteOutcome,
    ) -> None:
        """持久化写回结果。"""
        self._conn.execute(
            """
            INSERT OR REPLACE INTO erp_writes
                (idempotency_key, change_id, outcome_json, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                idempotency_key,
                change_id,
                outcome.model_dump_json(),
                datetime.now(timezone.utc).isoformat(),
            ),
        )

    def close(self) -> None:
        """关闭 ERP 数据库连接。"""
        with self._lock:
            self._conn.close()
