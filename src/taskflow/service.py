"""Application service: orchestration, validation and workflow rules."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from .domain import (
    Priority,
    Status,
    Task,
    normalize_description,
    normalize_title,
)
from .errors import TaskNotFoundError, ValidationError
from .repository import TaskRepository

MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 20

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(tz=UTC)


class TaskService:
    """Use-case layer.

    The repository and the clock are injected, which keeps unit tests
    deterministic (fixed timestamps) and lets integration tests swap in the
    real SQLite repository.
    """

    def __init__(self, repository: TaskRepository, clock: Clock = utc_now) -> None:
        self._repository = repository
        self._clock = clock

    def create(
        self,
        *,
        title: str,
        description: str | None = None,
        priority: Priority = Priority.MEDIUM,
    ) -> Task:
        now = self._clock()
        task = Task.new(
            title=normalize_title(title),
            description=normalize_description(description),
            priority=priority,
            now=now,
        )
        return self._repository.add(task)

    def get(self, task_id: int) -> Task:
        task = self._repository.get(task_id)
        if task is None:
            raise TaskNotFoundError(f"task {task_id} does not exist")
        return task

    def list(
        self,
        *,
        status: Status | None = None,
        query: str | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> tuple[list[Task], int]:
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise ValidationError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        if offset < 0:
            raise ValidationError("offset must be greater than or equal to 0")

        normalized_query = query.strip() if query else None
        items = self._repository.list(
            status=status,
            query=normalized_query or None,
            limit=limit,
            offset=offset,
        )
        total = self._repository.count(status=status, query=normalized_query or None)
        return items, total

    def change_status(self, task_id: int, target: Status) -> Task:
        task = self.get(task_id)
        updated = task.transition_to(target, now=self._clock())
        if updated is not task:
            self._repository.update(updated)
        return updated

    def delete(self, task_id: int) -> None:
        if not self._repository.delete(task_id):
            raise TaskNotFoundError(f"task {task_id} does not exist")
