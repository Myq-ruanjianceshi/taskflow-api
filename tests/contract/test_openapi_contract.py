"""Contract tests: the running API must match its published OpenAPI schema."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from taskflow.api import create_app

EXPECTED_ERRORS = {
    ("post", "/tasks"): {422},
    ("get", "/tasks"): {422},
    ("get", "/tasks/{task_id}"): {404, 422},
    ("patch", "/tasks/{task_id}/status"): {404, 409, 422},
    ("delete", "/tasks/{task_id}"): {404, 422},
}


@pytest.fixture(scope="module")
def client_app() -> Iterator[TestClient]:
    # The context manager runs the app lifespan, which closes the SQLite
    # connection that the factory created for this app.
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def spec(client_app: TestClient) -> dict:
    return client_app.app.openapi()


def validator_for(spec: dict, schema_name: str) -> Draft202012Validator:
    registry = Registry().with_resource(
        "urn:taskflow:openapi",
        Resource.from_contents(spec, default_specification=DRAFT202012),
    )
    return Draft202012Validator(
        {"$ref": f"urn:taskflow:openapi#/components/schemas/{schema_name}"},
        registry=registry,
    )


class TestDocumentedShape:
    def test_uses_openapi_3_1(self, spec: dict) -> None:
        assert spec["openapi"].startswith("3.1")

    def test_every_operation_is_documented(self, spec: dict) -> None:
        for path, methods in spec["paths"].items():
            for method, operation in methods.items():
                assert operation["summary"], (method, path)
                assert operation["tags"], (method, path)
                assert operation["operationId"], (method, path)

    def test_task_routes_document_exactly_their_failure_modes(self, spec: dict) -> None:
        for (method, path), expected in EXPECTED_ERRORS.items():
            documented = {
                int(code)
                for code in spec["paths"][path][method]["responses"]
                if code != "200" and code != "201" and code != "204"
            }
            assert documented == expected, (method, path, documented)

    def test_error_responses_reference_the_error_schema(self, spec: dict) -> None:
        for method, path in EXPECTED_ERRORS:
            responses = spec["paths"][path][method]["responses"]
            for code in EXPECTED_ERRORS[(method, path)]:
                schema = responses[str(code)]["content"]["application/json"]["schema"]
                assert schema == {"$ref": "#/components/schemas/ErrorOut"}

    def test_task_out_schema_is_complete(self, spec: dict) -> None:
        required = set(spec["components"]["schemas"]["TaskOut"]["required"])
        assert required == {
            "id",
            "title",
            "description",
            "priority",
            "status",
            "created_at",
            "updated_at",
        }

    def test_create_payload_forbids_unknown_fields(self, spec: dict) -> None:
        assert spec["components"]["schemas"]["TaskCreate"]["additionalProperties"] is False


class TestPayloadsMatchTheSpec:
    def test_health_payload(self, client: TestClient, spec: dict) -> None:
        validator_for(spec, "HealthOut").validate(client.get("/health").json())

    def test_created_task_payload(self, client: TestClient, spec: dict) -> None:
        payload = client.post("/tasks", json={"title": "contract"}).json()
        validator_for(spec, "TaskOut").validate(payload)

    def test_task_list_payload(self, client: TestClient, spec: dict) -> None:
        client.post("/tasks", json={"title": "contract"})
        validator_for(spec, "TaskListOut").validate(client.get("/tasks").json())

    def test_not_found_payload(self, client: TestClient, spec: dict) -> None:
        validator_for(spec, "ErrorOut").validate(client.get("/tasks/9999").json())

    def test_conflict_payload(self, client: TestClient, spec: dict) -> None:
        task_id = client.post("/tasks", json={"title": "contract"}).json()["id"]
        response = client.patch(f"/tasks/{task_id}/status", json={"status": "done"})
        assert response.status_code == 409
        validator_for(spec, "ErrorOut").validate(response.json())

    def test_schema_violation_payload(self, client: TestClient, spec: dict) -> None:
        response = client.post("/tasks", json={"title": "ok", "unknown": 1})
        assert response.status_code == 422
        validator_for(spec, "ErrorOut").validate(response.json())
