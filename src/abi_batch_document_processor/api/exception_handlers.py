import logging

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

from abi_batch_document_processor.api.dependencies import (
    is_batch_submission,
    is_business_request,
)
from abi_batch_document_processor.api.models.claims import ClaimSearchQuery
from abi_batch_document_processor.api.models.errors import ErrorResponse, error_response
from abi_batch_document_processor.api.models.ingestion import ClaimRequest
from abi_batch_document_processor.middleware.request_size import reject_large_body
from abi_batch_document_processor.services.exceptions import (
    BatchError,
    BatchValidationError,
    DuplicateClaimsError,
    IdempotencyConflictError,
    Issue,
)

logger = logging.getLogger(__name__)
_SERVER_FIELDS = frozenset({"status", "id", "batch_id", "created_at"})


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, handle_validation)
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(BatchValidationError, handle_batch_error)
    app.add_exception_handler(DuplicateClaimsError, handle_batch_error)
    app.add_exception_handler(IdempotencyConflictError, handle_batch_error)


async def handle_validation(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    if not is_business_request(request.scope):
        return await request_validation_exception_handler(request, exc)

    issues = []
    for error in exc.errors():
        kind = error["type"]
        if kind == "json_invalid":
            return _malformed_json(request)

        location = error["loc"]
        field = None
        index = None
        if location[:2] == ("body", "claims"):
            field = "claims"
            if len(location) >= 3 and isinstance(location[2], int):
                index = location[2]
            if len(location) >= 4 and (
                location[3] in ClaimRequest.model_fields
                or location[3] in _SERVER_FIELDS
            ):
                field = location[3]
        elif (
            len(location) == 2
            and location[0] == "body"
            and location[1] in _SERVER_FIELDS
        ):
            field = location[1]
        elif location == ("header", "Idempotency-Key"):
            field = "Idempotency-Key"
        elif (
            len(location) == 2
            and location[0] == "query"
            and location[1] in ClaimSearchQuery.model_fields
        ):
            field = location[1]
        elif len(location) == 2 and location[0] == "path":
            field = location[1]

        # Extra field names and all rejected input values come from the request.
        message = error["msg"]
        if kind == "extra_forbidden":
            message = (
                f"Remove {field}. The server sets this field."
                if field in _SERVER_FIELDS
                else "Remove the unsupported field."
            )
        issues.append(Issue(kind.upper(), message, index, field))

    _set_batch_outcome(request.scope, "validation_error")
    return error_response(
        422, "VALIDATION_ERROR", "Correct the highlighted issues and try again.", issues
    )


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
