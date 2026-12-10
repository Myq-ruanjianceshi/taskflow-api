"""Property-based tests with Hypothesis.

These check invariants that example-based tests tend to miss: pagination must
partition the result set for *any* page size, titles must round-trip for any
unicode input, and the transition table must be total.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from hypothesis import given, settings
from hypothesis import strategies as st

from taskflow.domain import (
    ALLOWED_TRANSITIONS,
    Priority,
    Status,
    Task,
    normalize_title,
)
from taskflow.errors import InvalidTransitionError, ValidationError
from taskflow.repository import SqliteTaskRepository
from taskflow.service import TaskService

NOW = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)
SETTINGS = settings(max_examples=25, deadline=None)


@contextmanager
def service_context() -> Iterator[TaskService]:
    repository = SqliteTaskRepository(":memory:")
    try:
        yield TaskService(repository, clock=lambda: NOW)
    finally:
        repository.close()


def make_task(status: Status) -> Task:
    return Task(
        id=1,
        title="task",
        description="",
        priority=Priority.MEDIUM,
        status=status,
        created_at=NOW,
        updated_at=NOW,
    )


@SETTINGS
@given(
    task_count=st.integers(min_value=1, max_value=10),
    page_size=st.integers(min_value=1, max_value=4),
)
def test_pagination_partitions_the_result_set(task_count: int, page_size: int) -> None:
    with service_context() as service:
        created_ids = [service.create(title=f"task-{index}").id for index in range(task_count)]

        collected: list[int] = []
        offset = 0
        while True:
            page, total = service.list(limit=page_size, offset=offset)
            assert total == task_count
            if not page:
                break
            collected.extend(task.id for task in page)
            offset += page_size

    assert collected == list(reversed(created_ids))
    assert len(collected) == len(set(collected)) == task_count


@SETTINGS
@given(st.text(min_size=1, max_size=200).filter(lambda value: value.strip()))
def test_titles_round_trip_after_trimming(raw_title: str) -> None:
    with service_context() as service:
        task = service.create(title=raw_title)

        assert task.title == normalize_title(raw_title)
        assert service.get(task.id).title == task.title


@SETTINGS
@given(
    raw_title=st.text(max_size=200).filter(lambda value: not value.strip()),
)
def test_blank_titles_are_rejected(raw_title: str) -> None:
    with service_context() as service:
        try:
            service.create(title=raw_title)
        except ValidationError:
            pass
        else:  # pragma: no cover - only reached on a real bug
            raise AssertionError(f"blank title {raw_title!r} was accepted")


@SETTINGS
@given(source=st.sampled_from(list(Status)), target=st.sampled_from(list(Status)))
def test_transition_table_is_total(source: Status, target: Status) -> None:
    task = make_task(source)

    if target is source:
        assert task.transition_to(target, now=NOW) is task
    elif target in ALLOWED_TRANSITIONS[source]:
        assert task.transition_to(target, now=NOW).status is target
    else:
        try:
            task.transition_to(target, now=NOW)
        except InvalidTransitionError:
            pass
        else:  # pragma: no cover - only reached on a real bug
            raise AssertionError(f"{source} -> {target} should have been rejected")


@SETTINGS
@given(search_term=st.text(max_size=40).filter(lambda value: "\x00" not in value))
def test_search_is_always_a_safe_filter(search_term: str) -> None:
    with service_context() as service:
        service.create(title="alpha", description="beta")

        _, total = service.list(query=search_term)
        assert 0 <= total <= 1
