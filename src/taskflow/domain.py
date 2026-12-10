"""Pure domain model: no FastAPI, no SQLite, no I/O.

Everything in this module is deterministic and therefore cheap to unit test.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from .errors import InvalidTransitionError, ValidationError

TITLE_MAX_LENGTH: Final = 120
DESCRIPTION_MAX_LENGTH: Final = 2000


class Priority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Status(StrEnum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"


#: The task workflow. Anything not listed here is rejected with a 409.
ALLOWED_TRANSITIONS: Final[Mapping[Status, frozenset[Status]]] = MappingProxyType(
    {
        Status.TODO: frozenset({Status.IN_PROGRESS, Status.DONE}),
        Status.IN_PROGRESS: frozenset({Status.DONE, Status.TODO}),
        Status.DONE: frozenset({Status.IN_PROGRESS}),
    }
)


def normalize_title(raw: str) -> str:
    """Trim and validate a task title.

    Raises:
        ValidationError: if the title is blank or too long.
    """
    title = raw.strip()
    if not title:
        raise ValidationError("title must not be blank")
    if len(title) > TITLE_MAX_LENGTH:
        raise ValidationError(f"title must be at most {TITLE_MAX_LENGTH} characters")
    return title


def normalize_description(raw: str | None) -> str:
    """Normalize an optional description to a trimmed string."""
    if raw is None:
        return ""
    description = raw.strip()
    if len(description) > DESCRIPTION_MAX_LENGTH:
        raise ValidationError(f"description must be at most {DESCRIPTION_MAX_LENGTH} characters")
    return description


@dataclass(frozen=True, slots=True)
class Task:
    """An immutable task snapshot.

    State changes go through :meth:`transition_to`, which returns a new
    instance; this keeps the workflow rules in one place and makes them
    trivial to test.
    """

    id: int
    title: str
    description: str
    priority: Priority
    status: Status
    created_at: datetime
    updated_at: datetime

    @classmethod
    def new(
        cls,
        *,
        title: str,
        description: str,
        priority: Priority,
        now: datetime,
    ) -> Task:
        """Build a brand-new task in the ``todo`` state."""
        return cls(
            id=0,
            title=title,
            description=description,
            priority=priority,
            status=Status.TODO,
            created_at=now,
            updated_at=now,
        )

    def transition_to(self, target: Status, *, now: datetime) -> Task:
        """Return a copy of the task moved to ``target``.

        A transition to the current status is a no-op and returns ``self``.

        Raises:
            InvalidTransitionError: if the workflow forbids the transition.
        """
        if target is self.status:
            return self
        if target not in ALLOWED_TRANSITIONS[self.status]:
            raise InvalidTransitionError(
                f"cannot move task {self.id} from {self.status.value} to {target.value}"
            )
        return replace(self, status=target, updated_at=now)
