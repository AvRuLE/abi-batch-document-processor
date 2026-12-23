import logging
from collections.abc import Sequence

from fastapi import FastAPI, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from abi_batch_document_processor.api.models.claims import ClaimSearchQuery
from abi_batch_document_processor.api.models.errors import ErrorResponse, error_response
from abi_batch_document_processor.api.models.ingestion import ClaimRequest
from abi_batch_document_processor.middleware.request_policy import (
    is_batch_submission,
    is_business_request,
)
from abi_batch_document_processor.middleware.request_size import reject_large_body
from abi_batch_document_processor.services.exceptions import (
    BatchError,
    BatchValidationError,
    Issue,
)

logger = logging.getLogger(__name__)
_SERVER_FIELDS = frozenset({"status", "id", "batch_id", "created_at"})
_SAFE_CLAIM_FIELDS = frozenset(ClaimRequest.model_fields) | _SERVER_FIELDS


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, handle_validation)
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(BatchError, handle_batch_error)


async def handle_validation(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    if not is_business_request(request.scope):
        return await request_validation_exception_handler(request, exc)

    issues = []
    for error in exc.errors():
        kind = error["type"]
        if kind == "json_invalid":
            return _malformed_json(request)

        issues.append(_validation_issue(kind, error["msg"], error["loc"]))

    _set_batch_outcome(request.scope, "validation_error")
    return error_response(
        422, "VALIDATION_ERROR", "Correct the highlighted issues and try again.", issues
    )


def _validation_issue(kind: str, message: str, location: Sequence[int | str]) -> Issue:
    # Unknown field names and rejected values may contain sensitive input.
    field: str | None = None
    claim_index: int | None = None
    match location:
        case "body", "claims", index, str(name), *_ if name in _SAFE_CLAIM_FIELDS:
            field = name
            claim_index = index if isinstance(index, int) else None
        case "body", "claims", int(index), *_:
            field = "claims"
            claim_index = index
        case "body", "claims", *_:
            field = "claims"
        case "body", str(name) if name in _SERVER_FIELDS:
            field = name
        case "header", "Idempotency-Key":
            field = "Idempotency-Key"
        case "query", str(name) if name in ClaimSearchQuery.model_fields:
            field = name
        case "path", str(name):
            field = name

    if kind == "extra_forbidden":
        message = (
            f"Remove {field}. The server sets this field."
            if field in _SERVER_FIELDS
            else "Remove the unsupported field."
        )
    return Issue(kind.upper(), message, claim_index, field)


def _set_batch_outcome(scope: Scope, outcome: str) -> None:
    if is_batch_submission(scope):
        # A committed receipt can precede a failure while preparing the response.
        scope.setdefault("state", {}).setdefault("batch_outcome", outcome)


def _malformed_json(request: Request) -> Response:
    _set_batch_outcome(request.scope, "malformed_json")
    return error_response(400, "MALFORMED_JSON", "Send a valid JSON object.")


async def handle_http_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)
    if not is_business_request(request.scope):
        return await http_exception_handler(request, exc)
    if is_batch_submission(request.scope):
        if exc.status_code == 400:
            return _malformed_json(request)
        if exc.status_code == 413:
            return reject_large_body(request.scope)

    if isinstance(exc.detail, dict):
        error = ErrorResponse.model_validate(exc.detail)
        return JSONResponse(
            error.model_dump(exclude_none=True),
            status_code=exc.status_code,
            headers=exc.headers,
        )
    code, message = {
        404: ("NOT_FOUND", "The requested resource was not found."),
        405: ("METHOD_NOT_ALLOWED", "This method is not allowed for the resource."),
    }.get(exc.status_code, ("REQUEST_FAILED", "The request could not be completed."))
    return error_response(exc.status_code, code, message, headers=exc.headers)


async def handle_batch_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, BatchError)
    status = 422 if isinstance(exc, BatchValidationError) else 409
    _set_batch_outcome(request.scope, exc.code.lower())
    return error_response(status, exc.code, exc.message, exc.issues)


def _database_unavailable(exc: Exception) -> bool:
    if isinstance(exc, PoolTimeout):
        return True
    if not isinstance(exc, DBAPIError):
        return False
    sqlstate = getattr(exc.orig, "sqlstate", None)
    if sqlstate is None:
        return exc.connection_invalidated or isinstance(exc, OperationalError)
    # PostgreSQL SQLSTATE distinguishes connection, lock, and capacity failures
    # that merit a retry from other errors wrapped in the same DBAPI class.
    return (
        exc.connection_invalidated
        or sqlstate.startswith("08")
        or sqlstate in {"55P03", "57P01", "57P02", "57P03", "53300"}
    )


class BusinessResponseMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not is_business_request(scope):
            await self.app(scope, receive, send)
            return

        started = False

        async def send_without_caching(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, receive, send_without_caching)
        except Exception as exc:
            # Starlette's generic 500 handler re-raises with raw exception details.
            # Return a sanitized response here and log only the exception's type.
            if _database_unavailable(exc):
                advice = (
                    "Retry with the same idempotency key."
                    if is_batch_submission(scope)
                    else "Try again shortly."
                )
                response = error_response(
                    503,
                    "DATABASE_UNAVAILABLE",
                    f"The database is temporarily unavailable or busy. {advice}",
                )
                outcome = "database_unavailable"
            else:
                response = error_response(
                    500, "INTERNAL_ERROR", "An unexpected error occurred."
                )
                outcome = "internal_error"

            if started:
                raise RuntimeError("Business response interrupted.") from None

            logger.error("Business request failed (%s).", type(exc).__name__)
            _set_batch_outcome(scope, outcome)
            await response(scope, receive, send_without_caching)
