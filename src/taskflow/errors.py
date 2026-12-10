"""Domain errors.

Every error carries a stable ``code`` so the HTTP layer can expose a
machine-readable error envelope without leaking implementation details.
"""

from __future__ import annotations


class TaskFlowError(Exception):
    """Base class for all expected, user-facing failures."""

    code = "taskflow_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ValidationError(TaskFlowError):
    """The request is syntactically valid JSON but semantically invalid."""

    code = "validation_error"


class TaskNotFoundError(TaskFlowError):
    """No task exists for the requested id."""

    code = "task_not_found"


class InvalidTransitionError(TaskFlowError):
    """The requested status transition is not allowed by the workflow."""

    code = "invalid_transition"
