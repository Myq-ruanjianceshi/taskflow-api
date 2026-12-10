"""HTTP layer: request/response models, routing and error mapping."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .domain import Priority, Status, Task
from .errors import InvalidTransitionError, TaskFlowError, TaskNotFoundError
from .repository import SqliteTaskRepository
from .service import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, TaskService

VERSION = "1.0.0"


class HealthOut(BaseModel):
    status: str
    version: str


class TaskCreate(BaseModel):
    """Payload for ``POST /tasks``.

    ``extra="forbid"`` turns typos such as ``titel`` into a 422 instead of
    silently dropping the field.
    """

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120, examples=["Write the test plan"])
    description: str = Field(default="", max_length=2000)
    priority: Priority = Priority.MEDIUM


class StatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Status


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    priority: Priority
    status: Status
    created_at: datetime
    updated_at: datetime


class TaskListOut(BaseModel):
    items: list[TaskOut]
    total: int
    limit: int
    offset: int


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[dict[str, Any]] | None = None


class ErrorOut(BaseModel):
    error: ErrorBody


_DOCUMENTED_ERRORS: dict[int, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"model": ErrorOut, "description": "Task not found"},
    status.HTTP_409_CONFLICT: {
        "model": ErrorOut,
        "description": "Status transition rejected by the workflow",
    },
    422: {"model": ErrorOut, "description": "Validation error"},
}


def documented_errors(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """Build the ``responses=`` mapping for the failures a route can produce."""
    return {code: _DOCUMENTED_ERRORS[code] for code in status_codes}


router = APIRouter()


def get_service(request: Request) -> TaskService:
    return cast(TaskService, request.app.state.service)


ServiceDep = Annotated[TaskService, Depends(get_service)]


@router.get("/health", response_model=HealthOut, tags=["meta"], summary="Liveness probe")
def health() -> HealthOut:
    return HealthOut(status="ok", version=VERSION)


@router.post(
    "/tasks",
    response_model=TaskOut,
    status_code=status.HTTP_201_CREATED,
    tags=["tasks"],
    summary="Create a task",
    responses=documented_errors(422),
)
def create_task(payload: TaskCreate, response: Response, service: ServiceDep) -> Task:
    task = service.create(
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
    )
    response.headers["Location"] = f"/tasks/{task.id}"
    return task


@router.get(
    "/tasks",
    response_model=TaskListOut,
    tags=["tasks"],
    summary="List tasks with filtering and pagination",
    responses=documented_errors(422),
)
def list_tasks(
    service: ServiceDep,
    task_status: Annotated[
        Status | None,
        Query(alias="status", description="Only return tasks in this status"),
    ] = None,
    q: Annotated[
        str | None,
        Query(max_length=200, description="Substring match on title/description"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TaskListOut:
    items, total = service.list(status=task_status, query=q, limit=limit, offset=offset)
    return TaskListOut(
        items=[TaskOut.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/tasks/{task_id}",
    response_model=TaskOut,
    tags=["tasks"],
    summary="Fetch one task",
    responses=documented_errors(404, 422),
)
def get_task(task_id: int, service: ServiceDep) -> Task:
    return service.get(task_id)


@router.patch(
    "/tasks/{task_id}/status",
    response_model=TaskOut,
    tags=["tasks"],
    summary="Move a task through the workflow",
    responses=documented_errors(404, 409, 422),
)
def update_status(task_id: int, payload: StatusUpdate, service: ServiceDep) -> Task:
    return service.change_status(task_id, payload.status)


@router.delete(
    "/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["tasks"],
    summary="Delete a task",
    responses=documented_errors(404, 422),
)
def delete_task(task_id: int, service: ServiceDep) -> Response:
    service.delete(task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _http_status_for(exc: TaskFlowError) -> int:
    if isinstance(exc, TaskNotFoundError):
        return status.HTTP_404_NOT_FOUND
    if isinstance(exc, InvalidTransitionError):
        return status.HTTP_409_CONFLICT
    return 422


def _register_exception_handlers(application: FastAPI) -> None:
    @application.exception_handler(TaskFlowError)
    async def handle_taskflow_error(_: Request, exc: TaskFlowError) -> JSONResponse:
        payload = ErrorOut(error=ErrorBody(code=exc.code, message=exc.message))
        return JSONResponse(status_code=_http_status_for(exc), content=payload.model_dump())

    @application.exception_handler(RequestValidationError)
    async def handle_request_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        payload = ErrorOut(
            error=ErrorBody(
                code="invalid_request",
                message="request validation failed",
                details=jsonable_encoder(exc.errors()),
            )
        )
        return JSONResponse(
            status_code=422,
            content=payload.model_dump(),
        )


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Close the repository this app created when the server shuts down."""
    yield
    owned = getattr(application.state, "owned_repository", None)
    if owned is not None:
        owned.close()


def create_app(service: TaskService | None = None) -> FastAPI:
    """Application factory.

    Passing a service makes the app fully injectable for tests (real SQLite on
    a temp file, or any repository implementation).
    """
    owned_repository: SqliteTaskRepository | None = None
    if service is None:
        owned_repository = SqliteTaskRepository()
        service = TaskService(owned_repository)

    application = FastAPI(
        title="TaskFlow API",
        version=VERSION,
        summary="Small task-management API used as a test-engineering showcase",
        description=(
            "CRUD-ish task API with an explicit workflow. "
            "The repository ships a five-layer pytest suite and a CI quality gate."
        ),
        lifespan=_lifespan,
    )
    application.state.service = service
    application.state.owned_repository = owned_repository
    application.include_router(router)
    _register_exception_handlers(application)
    return application
