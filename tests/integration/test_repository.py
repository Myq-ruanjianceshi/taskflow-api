"""Integration tests for the SQLite repository itself.

The API tests already exercise it indirectly; these cover the contract details
(missing rows, ordering, LIKE escaping) that are easy to get wrong.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from taskflow.domain import Priority, Status, Task
from taskflow.repository import SqliteTaskRepository

NOW = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)


def make_task(title: str, status: Status = Status.TODO) -> Task:
    return replace(
        Task.new(
            title=title,
            description="",
            priority=Priority.MEDIUM,
            now=NOW,
        ),
        status=status,
    )


def test_add_assigns_increasing_ids(repository: SqliteTaskRepository) -> None:
    first = repository.add(make_task("first"))
    second = repository.add(make_task("second"))

    assert (first.id, second.id) == (1, 2)


def test_get_returns_none_for_missing_row(repository: SqliteTaskRepository) -> None:
    assert repository.get(999) is None


def test_update_persists_every_mutable_field(repository: SqliteTaskRepository) -> None:
    created = repository.add(make_task("draft"))

    repository.update(
        Task(
            id=created.id,
            title="final",
            description="ready",
            priority=Priority.HIGH,
            status=Status.DONE,
            created_at=created.created_at,
            updated_at=datetime(2026, 2, 1, tzinfo=UTC),
        )
    )

    stored = repository.get(created.id)
    assert stored is not None
    assert stored.title == "final"
    assert stored.priority is Priority.HIGH
    assert stored.status is Status.DONE


def test_update_missing_row_raises_key_error(repository: SqliteTaskRepository) -> None:
    with pytest.raises(KeyError):
        repository.update(replace(make_task("ghost"), id=404))


def test_delete_reports_whether_a_row_existed(repository: SqliteTaskRepository) -> None:
    created = repository.add(make_task("temporary"))

    assert repository.delete(created.id) is True
    assert repository.delete(created.id) is False


def test_list_is_newest_first_and_paginates(repository: SqliteTaskRepository) -> None:
    for index in range(4):
        repository.add(make_task(f"task-{index}"))

    page = repository.list(status=None, query=None, limit=2, offset=1)

    assert [task.title for task in page] == ["task-2", "task-1"]
    assert repository.count(status=None, query=None) == 4


def test_list_filters_by_status(repository: SqliteTaskRepository) -> None:
    repository.add(make_task("todo"))
    repository.add(make_task("done", status=Status.DONE))

    rows = repository.list(status=Status.DONE, query=None, limit=10, offset=0)

    assert [task.title for task in rows] == ["done"]
    assert repository.count(status=Status.DONE, query=None) == 1


def test_list_escapes_like_wildcards(repository: SqliteTaskRepository) -> None:
    repository.add(make_task("100% done"))
    repository.add(make_task("100x done"))

    rows = repository.list(status=None, query="100%", limit=10, offset=0)

    assert [task.title for task in rows] == ["100% done"]
