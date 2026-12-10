"""TaskFlow: a small task-management API used as a test-engineering showcase."""

from __future__ import annotations

from .api import VERSION, create_app

__all__ = ["VERSION", "create_app"]
