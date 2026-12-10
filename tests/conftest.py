"""Shared fixtures.

The fixture graph mirrors the test pyramid:

* ``repository`` / ``clock`` are the seams for unit tests,
* ``service`` wires a real SQLite repository on a temp file,
* ``client`` exposes the FastAPI app through ``TestClient``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from taskflow.api import create_app
from taskflow.repository import SqliteTaskRepository
from taskflow.service import TaskService

FIXED_NOW = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)


@pytest.fixture
def clock() -> Callable[[], datetime]:
    return lambda: FIXED_NOW


@pytest.fixture
def repository(tmp_path) -> Iterator[SqliteTaskRepository]:
    repo = SqliteTaskRepository(tmp_path / "tasks.db")
    try:
        yield repo
    finally:
        repo.close()


@pytest.fixture
def service(repository: SqliteTaskRepository, clock: Callable[[], datetime]) -> TaskService:
    return TaskService(repository, clock=clock)


@pytest.fixture
def client(service: TaskService) -> Iterator[TestClient]:
    with TestClient(create_app(service)) as test_client:
        yield test_client
