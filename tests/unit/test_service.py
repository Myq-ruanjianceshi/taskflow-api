"""Unit tests for the service layer, using an in-memory repository double."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from fakes import InMemoryTaskRepository, MutableClock
from taskflow.domain import Priority, Status
from taskflow.errors import InvalidTransitionError, TaskNotFoundError, ValidationError
from taskflow.service import MAX_PAGE_SIZE, TaskService

NOW = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)


@pytest.fixture
def repository() -> InMemoryTaskRepository:
    return InMemoryTaskRepository()


@pytest.fixture
def clock() -> MutableClock:
    return MutableClock(NOW)


@pytest.fixture
def service(repository: InMemoryTaskRepository, clock: MutableClock) -> TaskService:
    return TaskService(repository, clock=clock)


class TestCreate:
    def test_default_clock_uses_utc(self) -> None:
        service = TaskService(InMemoryTaskRepository())
        task = service.create(title="clocked")

        assert task.created_at.tzinfo is not None
        assert task.created_at.utcoffset() == timedelta(0)

    def test_trims_the_title_and_sets_defaults(
        self, service: TaskService, repository: InMemoryTaskRepository
    ) -> None:
        task = service.create(title="  write tests  ")

        assert task.id == 1
        assert task.title == "write tests"
        assert task.status is Status.TODO
        assert task.priority is Priority.MEDIUM
        assert task.created_at == NOW
        assert repository.tasks[1] == task

    def test_keeps_the_requested_priority(self, service: TaskService) -> None:
        assert service.create(title="urgent", priority=Priority.HIGH).priority is Priority.HIGH

    def test_rejects_blank_titles_before_touching_storage(
        self, service: TaskService, repository: InMemoryTaskRepository
    ) -> None:
        with pytest.raises(ValidationError):
            service.create(title="   ")
        assert repository.calls == []


class TestGet:
    def test_returns_the_stored_task(self, service: TaskService) -> None:
        created = service.create(title="a task")
        assert service.get(created.id) == created

    def test_missing_task_raises(self, service: TaskService) -> None:
        with pytest.raises(TaskNotFoundError, match="task 999 does not exist"):
            service.get(999)


class TestList:
    def test_returns_items_and_total(self, service: TaskService) -> None:
        service.create(title="one")
        service.create(title="two")

        items, total = service.list()

        assert total == 2
        assert [item.title for item in items] == ["two", "one"]

    def test_pagination_is_forwarded_to_the_repository(
        self, service: TaskService, repository: InMemoryTaskRepository
    ) -> None:
        service.list(limit=5, offset=10)
        assert repository.calls[-1][1] == {
            "status": None,
            "query": None,
            "limit": 5,
            "offset": 10,
        }

    def test_blank_query_is_treated_as_no_filter(
        self, service: TaskService, repository: InMemoryTaskRepository
    ) -> None:
        service.list(query="   ")
        assert repository.calls[-1][1]["query"] is None

    def test_query_is_trimmed(
        self, service: TaskService, repository: InMemoryTaskRepository
    ) -> None:
        service.list(query="  api  ")
        assert repository.calls[-1][1]["query"] == "api"

    @pytest.mark.parametrize("limit", [0, -1, MAX_PAGE_SIZE + 1])
    def test_rejects_out_of_range_limits(self, service: TaskService, limit: int) -> None:
        with pytest.raises(ValidationError, match="limit must be between"):
            service.list(limit=limit)

    def test_rejects_negative_offsets(self, service: TaskService) -> None:
        with pytest.raises(ValidationError, match="offset must be greater than or equal to 0"):
            service.list(offset=-1)


class TestChangeStatus:
    def test_persists_allowed_transitions(
        self, service: TaskService, repository: InMemoryTaskRepository, clock: MutableClock
    ) -> None:
        task = service.create(title="workflow")
        clock.now = datetime(2026, 1, 16, tzinfo=UTC)

        updated = service.change_status(task.id, Status.IN_PROGRESS)

        assert updated.status is Status.IN_PROGRESS
        assert updated.updated_at == clock.now
        assert repository.tasks[task.id] == updated
        assert ("update", {"id": task.id}) in repository.calls

    def test_same_status_does_not_write(
        self, service: TaskService, repository: InMemoryTaskRepository
    ) -> None:
        task = service.create(title="noop")
        repository.calls.clear()

        assert service.change_status(task.id, Status.TODO) is not None
        assert repository.calls == []

    def test_forbidden_transition_raises(self, service: TaskService) -> None:
        task = service.create(title="workflow")
        with pytest.raises(InvalidTransitionError):
            service.change_status(task.id, Status.DONE)

    def test_missing_task_raises(self, service: TaskService) -> None:
        with pytest.raises(TaskNotFoundError):
            service.change_status(404, Status.DONE)


class TestDelete:
    def test_removes_the_task(
        self, service: TaskService, repository: InMemoryTaskRepository
    ) -> None:
        task = service.create(title="temporary")
        service.delete(task.id)
        assert task.id not in repository.tasks

    def test_missing_task_raises(self, service: TaskService) -> None:
        with pytest.raises(TaskNotFoundError, match="task 12 does not exist"):
            service.delete(12)
