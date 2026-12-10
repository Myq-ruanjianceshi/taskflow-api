"""End-to-end test against a real uvicorn process over TCP.

This is the only layer that proves the ASGI wiring, the HTTP stack and the
startup command work together; everything cheaper lives in the lower layers.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

SRC_DIR = Path(__file__).resolve().parents[2] / "src"
STARTUP_TIMEOUT_SECONDS = 20.0


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_until_healthy(url: str, process: subprocess.Popen[str]) -> None:
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output = process.stdout.read() if process.stdout else ""
            pytest.fail(f"server exited with {process.returncode}:\n{output}")
        try:
            response = httpx.get(url, timeout=1.0, trust_env=False)
            if response.status_code == 200:
                return
        except httpx.HTTPError as exc:  # server not listening yet
            last_error = exc
        time.sleep(0.1)
    pytest.fail(f"server did not become healthy within {STARTUP_TIMEOUT_SECONDS}s: {last_error}")


@pytest.fixture(scope="module")
def live_server() -> Iterator[str]:
    port = free_port()
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(SRC_DIR), env.get("PYTHONPATH", "")] if env.get("PYTHONPATH") else [str(SRC_DIR)]
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "taskflow.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        wait_until_healthy(f"{base_url}/health", process)
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - defensive
            process.kill()
            process.wait(timeout=5)
        if process.stdout is not None:
            process.stdout.close()


@pytest.mark.e2e
@pytest.mark.slow
def test_full_http_lifecycle(live_server: str) -> None:
    with httpx.Client(base_url=live_server, timeout=5.0, trust_env=False) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        created = client.post(
            "/tasks",
            json={"title": "E2E smoke", "description": "through a real socket", "priority": "high"},
        )
        assert created.status_code == 201
        task = created.json()
        assert task["status"] == "todo"
        assert created.headers["Location"] == f"/tasks/{task['id']}"

        started = client.patch(f"/tasks/{task['id']}/status", json={"status": "in_progress"})
        assert started.status_code == 200
        assert started.json()["status"] == "in_progress"

        listing = client.get("/tasks", params={"status": "in_progress"}).json()
        assert listing["total"] == 1
        assert listing["items"][0]["id"] == task["id"]

        assert client.delete(f"/tasks/{task['id']}").status_code == 204
        assert client.get(f"/tasks/{task['id']}").status_code == 404

        assert client.get("/openapi.json").status_code == 200
