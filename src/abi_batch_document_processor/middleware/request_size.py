from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from abi_batch_document_processor.api.models.errors import error_response
from abi_batch_document_processor.middleware.request_policy import is_batch_submission

MAX_BATCH_BODY_BYTES = 10 * 1024 * 1024


def reject_large_body(scope: Scope) -> JSONResponse:
    scope.setdefault("state", {})["batch_outcome"] = "payload_too_large"
    return error_response(
        413,
        "PAYLOAD_TOO_LARGE",
        "The request exceeds 10 MiB. Submit a smaller batch.",
    )


class BatchRequestSizeMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not is_batch_submission(scope):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        content_type = headers.get("content-type", "")
        if content_type.split(";", 1)[0].strip().lower() != "application/json":
            scope.setdefault("state", {})["batch_outcome"] = "unsupported_media_type"
            response = error_response(
                415, "UNSUPPORTED_MEDIA_TYPE", "Send the batch as application/json."
            )
            await response(scope, receive, send)
            return

        try:
            declared_size = int(headers.get("content-length", "0"))
        except ValueError:
            declared_size = 0
        if declared_size > MAX_BATCH_BODY_BYTES:
            response = reject_large_body(scope)
            await response(scope, receive, send)
            return

        bytes_received = 0

        async def receive_with_limit() -> Message:
            nonlocal bytes_received
            message = await receive()
            if message["type"] == "http.request":
                bytes_received += len(message.get("body", b""))
                if bytes_received > MAX_BATCH_BODY_BYTES:
                    raise HTTPException(status_code=413)
                if bytes_received == 0 and not message.get("more_body", False):
                    raise HTTPException(status_code=400)
            return message

        await self.app(scope, receive_with_limit, send)
