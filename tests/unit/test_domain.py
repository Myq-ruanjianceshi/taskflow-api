"""Unit tests for the pure domain model."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from taskflow.domain import (
    ALLOWED_TRANSITIONS,
    DESCRIPTION_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    Priority,
    Status,
    Task,
    normalize_description,
    normalize_title,
)
from taskflow.errors import InvalidTransitionError, ValidationError

NOW = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)
LATER = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)


def make_task(status: Status = Status.TODO) -> Task:
    return Task(
        id=7,
        title="Write the test plan",
        description="Cover the workflow",
        priority=Priority.HIGH,
        status=status,
        created_at=NOW,
        updated_at=NOW,
    )


class TestNormalizeTitle:
    def test_trims_surrounding_whitespace(self) -> None:
        assert normalize_title("  write tests \n") == "write tests"

    def test_keeps_inner_whitespace(self) -> None:
        assert normalize_title("write  the\ttests") == "write  the\ttests"

    @pytest.mark.parametrize("raw", ["", "   ", "\n\t "])
    def test_rejects_blank_titles(self, raw: str) -> None:
        with pytest.raises(ValidationError, match="title must not be blank"):
            normalize_title(raw)

    def test_accepts_exactly_the_maximum_length(self) -> None:
        title = "t" * TITLE_MAX_LENGTH
        assert normalize_title(title) == title

    def test_rejects_titles_over_the_maximum_length(self) -> None:
        with pytest.raises(ValidationError, match=f"at most {TITLE_MAX_LENGTH}"):
            normalize_title("t" * (TITLE_MAX_LENGTH + 1))

    def test_counts_length_after_trimming(self) -> None:
        padded = "  " + "t" * TITLE_MAX_LENGTH + "  "
        assert normalize_title(padded) == "t" * TITLE_MAX_LENGTH


class TestNormalizeDescription:
    def test_none_becomes_empty_string(self) -> None:
        assert normalize_description(None) == ""

    def test_trims_whitespace(self) -> None:
        assert normalize_description("  details  ") == "details"

    def test_rejects_descriptions_over_the_limit(self) -> None:
        with pytest.raises(ValidationError, match=f"at most {DESCRIPTION_MAX_LENGTH}"):
            normalize_description("d" * (DESCRIPTION_MAX_LENGTH + 1))


class TestTaskCreation:
    def test_new_tasks_start_in_todo(self) -> None:
        task = Task.new(
            title="Ship it",
            description="",
            priority=Priority.LOW,
            now=NOW,
        )
        assert task.status is Status.TODO
        assert task.id == 0
        assert task.created_at == task.updated_at == NOW


class TestTransitions:
    @pytest.mark.parametrize(
        ("source", "target"),
        [
            (Status.TODO, Status.IN_PROGRESS),
            (Status.IN_PROGRESS, Status.DONE),
            (Status.IN_PROGRESS, Status.TODO),
            (Status.DONE, Status.IN_PROGRESS),
        ],
    )
    def test_allowed_transitions_return_a_updated_copy(
        self, source: Status, target: Status
    ) -> None:
        task = make_task(source)
        updated = task.transition_to(target, now=LATER)

        assert updated is not task
        assert updated.status is target
        assert updated.updated_at == LATER
        assert updated.created_at == NOW
        # The original snapshot is untouched.
        assert task.status is source

    def test_transition_to_same_status_is_a_noop(self) -> None:
        task = make_task(Status.IN_PROGRESS)
        assert task.transition_to(Status.IN_PROGRESS, now=LATER) is task

    @pytest.mark.parametrize(
        ("source", "target"),
        [
            (Status.TODO, Status.DONE),
            (Status.DONE, Status.TODO),
        ],
    )
    def test_forbidden_transitions_raise(self, source: Status, target: Status) -> None:
        with pytest.raises(InvalidTransitionError, match="cannot move task 7"):
            make_task(source).transition_to(target, now=LATER)

    def test_transition_table_covers_every_status(self) -> None:
        assert set(ALLOWED_TRANSITIONS) == set(Status)

    def test_tasks_are_immutable(self) -> None:
        task = make_task()
        with pytest.raises(FrozenInstanceError):
            task.title = "mutated"  # type: ignore[misc]
