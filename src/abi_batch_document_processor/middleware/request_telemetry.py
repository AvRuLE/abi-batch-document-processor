import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from starlette._utils import get_route_path
from starlette.datastructures import Headers, MutableHeaders
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from abi_batch_document_processor.middleware.request_policy import is_batch_submission
from abi_batch_document_processor.observability import Observability

logger = logging.getLogger("abi_batch_document_processor.access")
logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False
request_id_pattern = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
methods = frozenset(
    {
        "GET",
        "HEAD",
        "POST",
        "PUT",
        "DELETE",
        "CONNECT",
        "OPTIONS",
        "TRACE",
        "PATCH",
        "QUERY",
    }
)
unmatched = "__unmatched__"
propagator = TraceContextTextMapPropagator()


class RequestTelemetryMiddleware:
    def __init__(self, app: ASGIApp, observability: Observability) -> None:
        self.app = app
        self.observability = observability

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or get_route_path(scope) == "/metrics":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        candidates = headers.getlist("x-request-id")
        request_id = (
            candidates[0]
            if len(candidates) == 1 and request_id_pattern.fullmatch(candidates[0])
            else uuid4().hex
        )
        method = scope["method"] if scope["method"] in methods else "_OTHER"
        parents = headers.getlist("traceparent")
        # Carry parent IDs and the sampling flag while keeping vendor state private.
        carrier = {"traceparent": parents[0]} if len(parents) == 1 else {}
        parent_context = propagator.extract(carrier)
        status_code: int | None = None
        error_type: str | None = None

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)["x-request-id"] = request_id
            await send(message)

        start = perf_counter()
        tracer = self.observability.provider.get_tracer(__name__)
        with (
            self.observability.active.track_inprogress(),
            tracer.start_as_current_span(
                method,
                context=parent_context,
                kind=SpanKind.SERVER,
                attributes={"http.request.method": method},
                record_exception=False,
                set_status_on_exception=False,
            ) as span,
        ):
            try:
                await self.app(scope, receive, send_with_request_id)
            except asyncio.CancelledError:
                error_type = "CancelledError"
                if status_code is None:
                    status_code = 499
                raise
            except Exception as exc:
                error_type = type(exc).__name__
                raise
            finally:
                duration = perf_counter() - start
                if status_code is None:
                    status_code = 500
                route = scope.get("route")
                route_template = route.path if isinstance(route, Route) else unmatched
                if route_template != unmatched:
                    span.update_name(f"{method} {route_template}")
                    span.set_attribute("http.route", route_template)
                span.set_attribute("http.response.status_code", status_code)
                if error_type is not None:
                    span.set_attribute("error.type", error_type)
                if status_code >= 500 or error_type:
                    span.set_status(Status(StatusCode.ERROR))
                labels = (method, route_template, str(status_code))
                self.observability.requests.labels(*labels).inc()
                self.observability.duration.labels(*labels).observe(duration)
                # The canonical submission will be counted if the client follows
                # the router's trailing-slash redirect.
                if is_batch_submission(scope) and status_code != 307:
                    state = scope.get("state", {})
                    fallback = (
                        "cancelled"
                        if error_type == "CancelledError"
                        else "unclassified"
                    )
                    self.observability.observe_batch(
                        state.get("batch_outcome", fallback),
                        state.get("batch_claim_count"),
                    )
                context = span.get_span_context()
                severity = (
                    logging.ERROR if status_code >= 500 or error_type else logging.INFO
                )
                event = {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "severity": logging.getLevelName(severity),
                    "service_name": self.observability.settings.otel_service_name,
                    "app_env": self.observability.settings.app_env,
                    "event": "http_request_completed",
                    "request_id": request_id,
                    "trace_id": f"{context.trace_id:032x}",
                    "span_id": f"{context.span_id:016x}",
                    "method": method,
                    "route": route_template,
                    "status_code": status_code,
                    "duration_seconds": duration,
                }
                if error_type is not None:
                    event["error_type"] = error_type
                logger.log(severity, json.dumps(event, separators=(",", ":")))
