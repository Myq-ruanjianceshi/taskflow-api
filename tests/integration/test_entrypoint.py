"""Smoke test for the ASGI entry point used by uvicorn and the container."""

from __future__ import annotations

from taskflow import main


def test_module_level_app_is_configured_and_closes_its_repository() -> None:
    assert main.app.title == "TaskFlow API"
    owned = main.app.state.owned_repository
    assert owned is not None
    owned.close()
