"""Integration tests: FastAPI app + real SQLite repository."""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient


def parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def create(client: TestClient, **overrides: object) -> dict:
    payload = {"title": "Write the test plan", **overrides}
    response = client.post("/tasks", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


class TestHealth:
    def test_reports_the_running_version(self, client: TestClient) -> None:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "version": "1.0.0"}


class TestCreate:
    def test_returns_201_location_and_defaults(self, client: TestClient) -> None:
        response = client.post("/tasks", json={"title": "  Write tests  "})

        assert response.status_code == 201
        assert response.headers["Location"] == "/tasks/1"
        body = response.json()
        assert body["id"] == 1
        assert body["title"] == "Write tests"
        assert body["description"] == ""
        assert body["priority"] == "medium"
        assert body["status"] == "todo"
        assert parse_datetime(body["created_at"]) == parse_datetime(body["updated_at"])

    def test_persists_priority_and_description(self, client: TestClient) -> None:
        body = create(
            client,
            title="Ship v1",
            description="  Cut the release  ",
            priority="high",
        )
        assert body["priority"] == "high"
        assert body["description"] == "Cut the release"

    def test_ids_increase(self, client: TestClient) -> None:
        first = create(client, title="one")
        second = create(client, title="two")
        assert second["id"] == first["id"] + 1

    def test_accepts_unicode_titles(self, client: TestClient) -> None:
        assert create(client, title="写测试 ✅")["title"] == "写测试 ✅"


class TestRead:
    def test_get_returns_the_created_task(self, client: TestClient) -> None:
        created = create(client)
        response = client.get(f"/tasks/{created['id']}")

        assert response.status_code == 200
        assert response.json() == created

    def test_missing_task_returns_the_error_envelope(self, client: TestClient) -> None:
        response = client.get("/tasks/999")

        assert response.status_code == 404
        assert response.json() == {
            "error": {
                "code": "task_not_found",
                "message": "task 999 does not exist",
                "details": None,
            }
        }


class TestList:
    def test_returns_newest_first_with_total(self, client: TestClient) -> None:
        create(client, title="first")
        create(client, title="second")
        create(client, title="third")

        body = client.get("/tasks").json()

        assert body["total"] == 3
        assert body["limit"] == 20
        assert body["offset"] == 0
        assert [item["title"] for item in body["items"]] == ["third", "second", "first"]

    def test_paginates_without_overlap(self, client: TestClient) -> None:
        for index in range(5):
            create(client, title=f"task-{index}")

        first = client.get("/tasks", params={"limit": 2, "offset": 0}).json()
        second = client.get("/tasks", params={"limit": 2, "offset": 2}).json()
        third = client.get("/tasks", params={"limit": 2, "offset": 4}).json()

        ids = [item["id"] for page in (first, second, third) for item in page["items"]]
        assert len(ids) == len(set(ids)) == 5
        assert first["total"] == second["total"] == third["total"] == 5

    def test_filters_by_status(self, client: TestClient) -> None:
        create(client, title="still todo")
        started = create(client, title="in progress")
        client.patch(f"/tasks/{started['id']}/status", json={"status": "in_progress"})

        body = client.get("/tasks", params={"status": "in_progress"}).json()

        assert body["total"] == 1
        assert body["items"][0]["title"] == "in progress"

    def test_filters_by_search_term_in_title_or_description(self, client: TestClient) -> None:
        create(client, title="Write API tests", description="")
        create(client, title="Unrelated", description="Uses HYPOTHESIS for properties")
        create(client, title="Something else", description="")

        body = client.get("/tasks", params={"q": "hypothesis"}).json()

        assert body["total"] == 1
        assert body["items"][0]["title"] == "Unrelated"

    def test_search_escapes_like_wildcards(self, client: TestClient) -> None:
        create(client, title="100% coverage")
        create(client, title="100x coverage")
        create(client, title="under_score")
        create(client, title="underXscore")

        percent = client.get("/tasks", params={"q": "100%"}).json()
        underscore = client.get("/tasks", params={"q": "under_score"}).json()

        assert [item["title"] for item in percent["items"]] == ["100% coverage"]
        assert [item["title"] for item in underscore["items"]] == ["under_score"]

    @pytest.mark.parametrize(
        ("params", "expected_status"),
        [
            ({"limit": 0}, 422),
            ({"limit": 101}, 422),
            ({"offset": -1}, 422),
            ({"status": "archived"}, 422),
        ],
    )
    def test_rejects_invalid_query_parameters(
        self, client: TestClient, params: dict, expected_status: int
    ) -> None:
        response = client.get("/tasks", params=params)
        assert response.status_code == expected_status
        assert response.json()["error"]["code"] == "invalid_request"


class TestUpdateStatus:
    def test_moves_a_task_through_the_workflow(self, client: TestClient) -> None:
        created = create(client)

        started = client.patch(f"/tasks/{created['id']}/status", json={"status": "in_progress"})
        done = client.patch(f"/tasks/{created['id']}/status", json={"status": "done"})

        assert started.status_code == 200
        assert started.json()["status"] == "in_progress"
        assert done.status_code == 200
        assert done.json()["status"] == "done"

    def test_forbidden_transition_returns_409(self, client: TestClient) -> None:
        created = create(client)

        response = client.patch(f"/tasks/{created['id']}/status", json={"status": "done"})

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "invalid_transition"
        assert "todo to done" in response.json()["error"]["message"]

    def test_self_transition_is_a_noop(self, client: TestClient) -> None:
        created = create(client)
        response = client.patch(f"/tasks/{created['id']}/status", json={"status": "todo"})

        assert response.status_code == 200
        assert response.json()["updated_at"] == created["updated_at"]

    def test_missing_task_returns_404(self, client: TestClient) -> None:
        response = client.patch("/tasks/404/status", json={"status": "done"})
        assert response.status_code == 404

    def test_invalid_status_value_returns_422(self, client: TestClient) -> None:
        created = create(client)
        response = client.patch(f"/tasks/{created['id']}/status", json={"status": "archived"})

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_request"


class TestDelete:
    def test_deletes_and_then_returns_404(self, client: TestClient) -> None:
        created = create(client)

        deleted = client.delete(f"/tasks/{created['id']}")
        missing = client.get(f"/tasks/{created['id']}")

        assert deleted.status_code == 204
        assert deleted.content == b""
        assert missing.status_code == 404

    def test_deleting_twice_returns_404(self, client: TestClient) -> None:
        created = create(client)
        client.delete(f"/tasks/{created['id']}")
        assert client.delete(f"/tasks/{created['id']}").status_code == 404


class TestValidation:
    def test_blank_title_uses_the_domain_error_code(self, client: TestClient) -> None:
        response = client.post("/tasks", json={"title": "   "})

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"
        assert response.json()["error"]["message"] == "title must not be blank"

    @pytest.mark.parametrize(
        ("payload", "code"),
        [
            ({}, "invalid_request"),
            ({"title": "x" * 121}, "invalid_request"),
            ({"title": "ok", "priority": "urgent"}, "invalid_request"),
            ({"title": "ok", "description": "d" * 2001}, "invalid_request"),
            ({"title": "ok", "unexpected": True}, "invalid_request"),
        ],
    )
    def test_schema_violations_use_the_request_error_code(
        self, client: TestClient, payload: dict, code: str
    ) -> None:
        response = client.post("/tasks", json=payload)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == code

    def test_validation_details_are_exposed(self, client: TestClient) -> None:
        response = client.post("/tasks", json={})
        details = response.json()["error"]["details"]
        assert isinstance(details, list)
        assert details[0]["loc"] == ["body", "title"]
