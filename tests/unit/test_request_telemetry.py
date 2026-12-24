import asyncio
import json
import threading
from contextlib import asynccontextmanager

import pytest
from httpx import ASGITransport, AsyncClient
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from abi_batch_document_processor import observability
from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.main import create_app
from abi_batch_document_processor.middleware.request_telemetry import logger
from abi_batch_document_processor.observability import Observability


@asynccontextmanager
async def client_for(app):
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        yield client


@pytest.fixture
def capture_telemetry(monkeypatch, caplog):
    exporter = InMemorySpanExporter()
    new_provider = Observability._new_provider

    def provider(observability):
        result = new_provider(observability)
        result.add_span_processor(SimpleSpanProcessor(exporter))
        return result

    monkeypatch.setattr(Observability, "_new_provider", provider)
    logger.addHandler(caplog.handler)
    try:
        yield exporter, caplog
    finally:
        logger.removeHandler(caplog.handler)


async def test_failed_requests_correlate_telemetry_without_leaking_request_data(
    capture_telemetry,
):
    # Given a route that fails with a private diagnostic.
    exporter, logs = capture_telemetry
    app = create_app(Settings(_env_file=None, app_env="local"))

    @app.post("/documents/{document_id}")
    async def fail(document_id: str):
        raise RuntimeError(f"SQL info for {document_id}")

    parent_trace = "0123456789abcdef0123456789abcdef"
    parent_span = "fedcba9876543210"

    # When a request supplies trace context, a request ID, and private data.
    async with client_for(app) as client:
        response = await client.post(
            "/documents/path-secret?token=query-secret",
            headers={
                "traceparent": f"00-{parent_trace}-{parent_span}-01",
                "tracestate": "secret=state-secret",
                "authorization": "Bearer header-secret",
                "x-request-id": "browser_123",
            },
            content="body-secret",
        )
        metrics = await client.get("/metrics")

    # Then the response and telemetry correlate without exposing private data.
    assert response.status_code == 500
    assert response.headers["x-request-id"] == "browser_123"
    [record] = logs.records
    event = json.loads(record.getMessage())
    [span] = exporter.get_finished_spans()
    assert event["request_id"] == "browser_123"
    assert event["trace_id"] == parent_trace
    assert event["span_id"] == f"{span.context.span_id:016x}"
    assert event["route"] == "/documents/{document_id}"
    assert event["status_code"] == 500
    assert event["error_type"] == "RuntimeError"
    assert span.parent.span_id == int(parent_span, 16)
    assert span.name == "POST /documents/{document_id}"
    assert span.status.status_code == trace.StatusCode.ERROR
    assert span.events == ()
    assert span.attributes["http.response.status_code"] == 500
    assert span.attributes["error.type"] == "RuntimeError"
    assert "secret" not in span.to_json()
    assert "secret" not in record.getMessage()
    assert "secret" not in metrics.text
    assert 'route="/documents/{document_id}",status_code="500"} 1.0' in metrics.text


async def test_unmatched_requests_bound_labels_and_replace_oversized_ids():
    # Given two apps with separate metrics registries.
    app = create_app(Settings(_env_file=None, app_env="local"))
    other_app = create_app(Settings(_env_file=None, app_env="local"))

    # When one app receives unmatched requests with oversized request IDs.
    async with client_for(app) as client, client_for(other_app) as other:
        for index in range(3):
            response = await client.request(
                f"WEIRD{index}",
                f"/unmatched/{index}",
                headers={"x-request-id": "x" * 65},
            )
            assert response.status_code == 404
            assert len(response.headers["x-request-id"]) == 32
        scrape = (await client.get("/metrics")).text
        isolated = (await other.get("/metrics")).text

    # Then only that app records the requests under bounded labels.
    counter = (
        'abi_http_requests_total{method="_OTHER",route="__unmatched__",'
        'status_code="404"}'
    )
    assert f"{counter} 3.0" in scrape
    assert counter not in isolated
    assert 'route="/metrics"' not in scrape
    assert "WEIRD" not in scrape
    assert 'abi_db_pool_connections{state="idle"} 0.0' in scrape
    assert 'abi_db_pool_connections{state="used"} 0.0' in scrape
    assert "abi_db_pool_capacity 4.0" in scrape


async def test_cancellation_keeps_concurrent_request_traces_isolated(capture_telemetry):
    # Given two requests can wait in flight independently.
    exporter, logs = capture_telemetry
    app = create_app(Settings(_env_file=None, app_env="local"))
    started = asyncio.Queue()
    release = asyncio.Event()

    @app.get("/wait/{name}")
    async def wait(name: str):
        await started.put(name)
        await release.wait()
        return {
            "trace_id": f"{trace.get_current_span().get_span_context().trace_id:032x}"
        }

    # When one request is cancelled while the other completes.
    async with client_for(app) as client:
        first = asyncio.create_task(client.get("/wait/first"))
        assert await started.get() == "first"
        second = asyncio.create_task(client.get("/wait/second"))
        assert await started.get() == "second"
        metrics = await client.get("/metrics")
        assert "abi_http_requests_in_progress 2.0" in metrics.text
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        metrics = await client.get("/metrics")
        assert "abi_http_requests_in_progress 1.0" in metrics.text
        assert 'route="/wait/{name}",status_code="499"} 1.0' in metrics.text
        assert 'status_code="500"' not in metrics.text
        release.set()
        response = await second
        metrics = await client.get("/metrics")
        assert "abi_http_requests_in_progress 0.0" in metrics.text

    # Then both requests retain distinct trace IDs and the cancellation is recorded.
    events = [json.loads(record.getMessage()) for record in logs.records]
    assert len({event["trace_id"] for event in events}) == 2
    assert events[0]["error_type"] == "CancelledError"
    assert events[0]["status_code"] == 499
    assert events[1]["trace_id"] == response.json()["trace_id"]
    assert len(exporter.get_finished_spans()) == 2


async def test_zero_sampling_ratio_only_keeps_requests_with_sampled_parents(
    capture_telemetry,
):
    # Given a local trace sampling ratio of zero.
    exporter, _ = capture_telemetry
    settings = Settings(_env_file=None, app_env="local", otel_traces_sampler_arg=0)

    # When requests arrive with and without a sampled parent.
    async with client_for(create_app(settings)) as client:
        await client.get("/api/v1/health/live")
        await client.get(
            "/api/v1/health/live",
            headers={
                "traceparent": "00-0123456789abcdef0123456789abcdef-fedcba9876543210-01"
            },
        )

    # Then only the inherited sampled request is exported.
    [span] = exporter.get_finished_spans()
    assert span.parent.is_remote


async def test_app_lifespan_starts_the_exporter_and_drains_it_off_the_event_loop(
    monkeypatch,
):
    # Given a configured exporter that records startup and shutdown.
    constructed = []
    closed = []

    class Exporter(InMemorySpanExporter):
        def __init__(self, *, endpoint, timeout):
            super().__init__()
            constructed.append((endpoint, timeout, self))

        def shutdown(self):
            closed.append((threading.get_ident(), self.get_finished_spans()))
            super().shutdown()

    monkeypatch.setattr(observability, "OTLPSpanExporter", Exporter)
    endpoint = "http://127.0.0.1:4318/v1/traces"
    settings = Settings(
        _env_file=None, app_env="local", otel_exporter_otlp_traces_endpoint=endpoint
    )
    app = create_app(settings)
    assert not constructed

    # When the application lifespan serves a request and exits.
    async with app.router.lifespan_context(app), client_for(app) as client:
        assert len(constructed) == 1
        assert constructed[0][:2] == (endpoint, 3)
        response = await client.get("/api/v1/health/live")
        assert response.status_code == 200
        assert not closed

    # Then shutdown drains its span on a worker thread.
    [(export_thread, spans)] = closed
    assert export_thread != threading.get_ident()
    assert [span.name for span in spans] == ["GET /api/v1/health/live"]
