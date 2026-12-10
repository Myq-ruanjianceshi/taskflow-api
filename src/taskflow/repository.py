"""Persistence layer.

The service depends on the ``TaskRepository`` protocol, so unit tests can use
a lightweight fake while integration tests exercise the real SQLite
implementation against a temp file.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from threading import RLock
from typing import Protocol

from .domain import Priority, Status, Task

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    priority    TEXT    NOT NULL,
    status      TEXT    NOT NULL,
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
"""


class TaskRepository(Protocol):
    """Storage contract used by :class:`taskflow.service.TaskService`."""

    def add(self, task: Task) -> Task:
        """Persist ``task`` and return it with the assigned id."""
        ...

    def get(self, task_id: int) -> Task | None: ...

    def update(self, task: Task) -> Task: ...

    def delete(self, task_id: int) -> bool: ...

    def list(
        self,
        *,
        status: Status | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> list[Task]: ...

    def count(self, *, status: Status | None, query: str | None) -> int: ...


def _like_pattern(term: str) -> str:
    """Build a case-insensitive substring pattern, escaping LIKE wildcards."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _where(status: Status | None, query: str | None) -> tuple[str, list[object]]:
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("status = ?")
        params.append(status.value)
    if query:
        clauses.append("(title LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\')")
        pattern = _like_pattern(query)
        params.extend([pattern, pattern])
    if not clauses:
        return "", params
    return " WHERE " + " AND ".join(clauses), params


def _row_to_task(row: sqlite3.Row) -> Task:
    return Task(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        priority=Priority(row["priority"]),
        status=Status(row["status"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


class SqliteTaskRepository:
    """Thread-safe SQLite repository.

    A single connection guarded by a re-entrant lock is enough for this API's
    traffic profile and keeps the test setup to a temp file or ``:memory:``.
    """

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._lock = RLock()
        self._connection = sqlite3.connect(str(database), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        with self._lock, self._connection:
            self._connection.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def add(self, task: Task) -> Task:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "INSERT INTO tasks (title, description, priority, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    task.title,
                    task.description,
                    task.priority.value,
                    task.status.value,
                    task.created_at.isoformat(),
                    task.updated_at.isoformat(),
                ),
            )
            task_id = cursor.lastrowid
            if task_id is None:  # pragma: no cover - sqlite always assigns one
                raise RuntimeError("sqlite did not assign a task id")
        return Task(
            id=task_id,
            title=task.title,
            description=task.description,
            priority=task.priority,
            status=task.status,
            created_at=task.created_at,
            updated_at=task.updated_at,
        )

    def get(self, task_id: int) -> Task | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
        return None if row is None else _row_to_task(row)

    def update(self, task: Task) -> Task:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE tasks SET title = ?, description = ?, priority = ?, status = ?, "
                "updated_at = ? WHERE id = ?",
                (
                    task.title,
                    task.description,
                    task.priority.value,
                    task.status.value,
                    task.updated_at.isoformat(),
                    task.id,
                ),
            )
            if cursor.rowcount == 0:
                raise KeyError(task.id)
        return task

    def delete(self, task_id: int) -> bool:
        with self._lock, self._connection:
            cursor = self._connection.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cursor.rowcount > 0

    def list(
        self,
        *,
        status: Status | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> list[Task]:
        condition, params = _where(status, query)
        sql = f"SELECT * FROM tasks{condition} ORDER BY id DESC LIMIT ? OFFSET ?"
        with self._lock:
            rows: Iterable[sqlite3.Row] = self._connection.execute(
                sql, [*params, limit, offset]
            ).fetchall()
        return [_row_to_task(row) for row in rows]

    def count(self, *, status: Status | None, query: str | None) -> int:
        condition, params = _where(status, query)
        with self._lock:
            row = self._connection.execute(
                f"SELECT COUNT(*) AS total FROM tasks{condition}", params
            ).fetchone()
        assert row is not None
        return int(row["total"])
