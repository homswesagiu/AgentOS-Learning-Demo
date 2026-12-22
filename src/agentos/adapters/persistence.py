"""任务状态、审计事件、受治理变更和 Outbox 的 SQLite 存储。"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agentos.domain.contracts import (
    ChangeStatus,
    OutboxEntry,
    PurchaseRequestChange,
    TaskRecord,
)
from agentos.ports import AuditEvent


class SQLiteTaskStore:
    """SQLite 任务状态存储。

    F1 用它持久化业务任务状态；节点级的 LangGraph checkpoint 由运行时
    的官方 SQLite checkpointer 负责。
    """

    def __init__(self, path: str | Path) -> None:
        """打开任务数据库并初始化表结构。"""
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(self._path),
            timeout=30.0,
            check_same_thread=False,
        )
        self._conn.execute("PRAGMA busy_timeout = 30000")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                trace_id TEXT NOT NULL,
                status TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def save(self, record: TaskRecord) -> None:
        """保存任务记录。"""
        payload = record.model_dump_json()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO tasks (task_id, trace_id, status, payload, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    trace_id = excluded.trace_id,
                    status = excluded.status,
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (
                    record.task_id,
                    record.trace_id,
                    record.status,
                    payload,
                    record.created_at.isoformat(),
                    record.updated_at.isoformat(),
                ),
            )

    def get(self, task_id: str) -> TaskRecord | None:
        """读取任务记录。"""
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        if row is None:
            return None
        return TaskRecord.model_validate_json(row[0])

    def close(self) -> None:
        """关闭任务数据库连接。"""
        with self._lock:
            self._conn.close()


class SQLiteChangeStore:
    """变更单、审批和 Outbox 的持久化业务存储。"""

    ACTIVE_STATUSES = (
        "evaluating",
        "pending_approval",
        "queued",
        "processing",
        "manual_review",
    )

    def __init__(self, path: str | Path) -> None:
        """打开变更数据库并初始化表结构。"""
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(self._path),
            timeout=30.0,
            check_same_thread=False,
        )
        self._conn.execute("PRAGMA busy_timeout = 30000")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS changes (
                change_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                suggestion_id TEXT NOT NULL,
                purchase_request_id TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL,
                version INTEGER NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_changes_status ON changes(status)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_changes_request ON changes(purchase_request_id)"
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS outbox (
                outbox_id TEXT PRIMARY KEY,
                change_id TEXT NOT NULL UNIQUE,
                idempotency_key TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def save_change(self, change: PurchaseRequestChange) -> None:
        """保存变更单。"""
        with self._lock, self._conn:
            self._save_change(change)

    def _save_change(self, change: PurchaseRequestChange) -> None:
        """在当前事务中保存变更单。"""
        self._conn.execute(
            """
            INSERT INTO changes
                (change_id, task_id, suggestion_id, purchase_request_id,
                 idempotency_key, status, version, payload, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(change_id) DO UPDATE SET
                task_id = excluded.task_id,
                suggestion_id = excluded.suggestion_id,
                purchase_request_id = excluded.purchase_request_id,
                idempotency_key = excluded.idempotency_key,
                status = excluded.status,
                version = excluded.version,
                payload = excluded.payload,
                updated_at = excluded.updated_at
            """,
            (
                change.change_id,
                change.task_id,
                change.suggestion_id,
                change.patch.purchase_request_id,
                change.idempotency_key,
                change.status,
                change.version,
                change.model_dump_json(),
                change.created_at.isoformat(),
                change.updated_at.isoformat(),
            ),
        )

    def get_change(self, change_id: str) -> PurchaseRequestChange | None:
        """读取变更单。"""
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM changes WHERE change_id = ?",
                (change_id,),
            ).fetchone()
        if row is None:
            return None
        return PurchaseRequestChange.model_validate_json(row[0])

    def get_change_by_idempotency(
        self, idempotency_key: str
    ) -> PurchaseRequestChange | None:
        """按幂等键读取变更单。"""
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM changes WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        if row is None:
            return None
        return PurchaseRequestChange.model_validate_json(row[0])

    def list_changes(
        self, status: ChangeStatus | None = None
    ) -> list[PurchaseRequestChange]:
        """按状态列出变更单。"""
        with self._lock:
            if status is None:
                rows = self._conn.execute(
                    "SELECT payload FROM changes ORDER BY created_at, change_id"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT payload FROM changes WHERE status = ? ORDER BY created_at, change_id",
                    (status,),
                ).fetchall()
        return [PurchaseRequestChange.model_validate_json(row[0]) for row in rows]

    def list_active_changes_for_request(
        self, purchase_request_id: str
    ) -> list[PurchaseRequestChange]:
        """列出目标采购申请的活跃变更。"""
        placeholders = ",".join("?" for _ in self.ACTIVE_STATUSES)
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT payload FROM changes
                WHERE purchase_request_id = ? AND status IN ({placeholders})
                ORDER BY created_at, change_id
                """,
                (purchase_request_id, *self.ACTIVE_STATUSES),
            ).fetchall()
        return [PurchaseRequestChange.model_validate_json(row[0]) for row in rows]

    def save_change_and_outbox(
        self,
        change: PurchaseRequestChange,
        entry: OutboxEntry,
    ) -> None:
        """原子保存变更单和 Outbox 条目。"""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._save_change(change)
                self._conn.execute(
                    """
                    INSERT INTO outbox
                        (outbox_id, change_id, idempotency_key, status, payload,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(outbox_id) DO UPDATE SET
                        change_id = excluded.change_id,
                        idempotency_key = excluded.idempotency_key,
                        status = excluded.status,
                        payload = excluded.payload,
                        updated_at = excluded.updated_at
                    """,
                    (
                        entry.outbox_id,
                        entry.change_id,
                        entry.idempotency_key,
                        entry.status,
                        entry.model_dump_json(),
                        entry.created_at.isoformat(),
                        entry.updated_at.isoformat(),
                    ),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def get_outbox(self, outbox_id: str) -> OutboxEntry | None:
        """读取 Outbox 条目。"""
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM outbox WHERE outbox_id = ?",
                (outbox_id,),
            ).fetchone()
        if row is None:
            return None
        return OutboxEntry.model_validate_json(row[0])

    def claim_due_outbox(
        self,
        *,
        now: datetime,
        lease_seconds: float,
        limit: int,
    ) -> list[OutboxEntry]:
        """领取到期 Outbox 并设置 lease。"""
        if limit <= 0:
            return []
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                rows = self._conn.execute(
                    """
                    SELECT payload FROM outbox
                    WHERE status IN ('pending', 'processing')
                    """
                ).fetchall()
                entries = [OutboxEntry.model_validate_json(row[0]) for row in rows]
                due: list[OutboxEntry] = []
                for entry in entries:
                    if entry.status == "pending":
                        if entry.next_attempt_at <= now:
                            due.append(entry)
                    elif entry.status == "processing":
                        if entry.lease_until is not None and entry.lease_until <= now:
                            due.append(entry)
                due.sort(key=lambda item: (item.next_attempt_at, item.created_at, item.outbox_id))
                claimed: list[OutboxEntry] = []
                for entry in due[:limit]:
                    entry.status = "processing"
                    entry.attempts += 1
                    entry.lease_until = now + timedelta(seconds=lease_seconds)
                    entry.updated_at = now
                    self._conn.execute(
                        "UPDATE outbox SET status = ?, payload = ?, updated_at = ? WHERE outbox_id = ?",
                        (
                            entry.status,
                            entry.model_dump_json(),
                            entry.updated_at.isoformat(),
                            entry.outbox_id,
                        ),
                    )
                    claimed.append(entry)
                self._conn.commit()
                return claimed
            except Exception:
                self._conn.rollback()
                raise

    def close(self) -> None:
        """关闭变更数据库连接。"""
        with self._lock:
            self._conn.close()


class SQLiteAuditSink:
    """只追加的 SQLite 业务审计存储。

    该接口只暴露插入和读取方法；业务审计记录不会通过本接口更新或删除。
    """

    def __init__(self, path: str | Path) -> None:
        """打开审计数据库并初始化表结构。"""
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(self._path),
            timeout=30.0,
            check_same_thread=False,
        )
        self._conn.execute("PRAGMA busy_timeout = 30000")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                event_id TEXT PRIMARY KEY,
                trace_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                actor TEXT NOT NULL,
                event_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_task_id ON audit_events(task_id)"
        )
        self._conn.commit()

    def record(self, event: AuditEvent) -> None:
        """追加写入审计事件。"""
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO audit_events
                    (event_id, trace_id, task_id, event_type, actor, event_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.trace_id,
                    event.task_id,
                    event.event_type,
                    event.actor,
                    event.model_dump_json(),
                    event.created_at.isoformat(),
                ),
            )

    def list_events(self, task_id: str) -> list[AuditEvent]:
        """读取指定任务的审计事件。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT event_json FROM audit_events WHERE task_id = ? ORDER BY rowid",
                (task_id,),
            ).fetchall()
        return [AuditEvent.model_validate_json(row[0]) for row in rows]

    def close(self) -> None:
        """关闭审计数据库连接。"""
        with self._lock:
            self._conn.close()
