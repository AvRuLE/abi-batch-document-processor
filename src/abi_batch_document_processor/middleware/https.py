from starlette.types import ASGIApp, Receive, Scope, Send

from abi_batch_document_processor.api.models.errors import error_response


class RequireHTTPSMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # The ASGI server determines the scheme, including trusted proxy headers.
        if scope["type"] == "http" and scope.get("scheme") != "https":
            response = error_response(
                403,
                "HTTPS_REQUIRED",
                "Use HTTPS to access this API.",
                headers={"Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)
