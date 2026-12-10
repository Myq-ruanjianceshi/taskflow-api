"""Test doubles for the service unit tests.

This fake implements the same contract as ``SqliteTaskRepository`` but keeps
everything in dictionaries, so service tests stay fast and can inspect which
repository calls happened.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from taskflow.domain import Status, Task


class InMemoryTaskRepository:
    def __init__(self) -> None:
        self.tasks: dict[int, Task] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._next_id = 1

    def add(self, task: Task) -> Task:
        self.calls.append(("add", {"title": task.title}))
        stored = Task(
            id=self._next_id,
            title=task.title,
            description=task.description,
            priority=task.priority,
            status=task.status,
            created_at=task.created_at,
            updated_at=task.updated_at,
        )
        self.tasks[stored.id] = stored
        self._next_id += 1
        return stored

    def get(self, task_id: int) -> Task | None:
        return self.tasks.get(task_id)

    def update(self, task: Task) -> Task:
        self.calls.append(("update", {"id": task.id}))
        self.tasks[task.id] = task
        return task

    def delete(self, task_id: int) -> bool:
        self.calls.append(("delete", {"id": task_id}))
        return self.tasks.pop(task_id, None) is not None

    def list(
        self,
        *,
        status: Status | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> list[Task]:
        self.calls.append(
            ("list", {"status": status, "query": query, "limit": limit, "offset": offset})
        )
        rows = sorted(self.tasks.values(), key=lambda task: task.id, reverse=True)
        if status is not None:
            rows = [task for task in rows if task.status is status]
        if query:
            needle = query.lower()
            rows = [
                task
                for task in rows
                if needle in task.title.lower() or needle in task.description.lower()
            ]
        return rows[offset : offset + limit]

    def count(self, *, status: Status | None, query: str | None) -> int:
        rows = list(self.tasks.values())
        if status is not None:
            rows = [task for task in rows if task.status is status]
        if query:
            needle = query.lower()
            rows = [
                task
                for task in rows
                if needle in task.title.lower() or needle in task.description.lower()
            ]
        return len(rows)


class MutableClock:
    """A clock the test can move forward explicitly."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now
