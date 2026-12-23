from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    GCCollector,
    Histogram,
    PlatformCollector,
    ProcessCollector,
    generate_latest,
)

from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.data.postgres import Postgres

_BATCH_OUTCOMES = (
    "created",
    "replayed",
    "malformed_json",
    "payload_too_large",
    "unsupported_media_type",
    "validation_error",
    "duplicate_claims",
    "idempotency_key_conflict",
    "database_unavailable",
    "internal_error",
    "cancelled",
    "unclassified",
)


class Observability:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.provider = self._new_provider()
        self.registry = CollectorRegistry()
        GCCollector(registry=self.registry)
        PlatformCollector(registry=self.registry)
        ProcessCollector(registry=self.registry)
        labels = ("method", "route", "status_code")
        self.requests = Counter(
            "abi_http_requests",
            "Completed HTTP requests",
            labels,
            registry=self.registry,
        )
        self.duration = Histogram(
            "abi_http_request_duration_seconds",
            "HTTP request duration in seconds",
            labels,
            registry=self.registry,
        )
        self.active = Gauge(
            "abi_http_requests_in_progress",
            "HTTP requests in progress",
            registry=self.registry,
        )
        batch_submissions = Counter(
            "batch_submissions",
            "Batch submissions by outcome",
            ("outcome",),
            registry=self.registry,
        )
        self.batch_submissions = {
            outcome: batch_submissions.labels(outcome=outcome)
            for outcome in _BATCH_OUTCOMES
        }
        self.claims_ingested = Counter(
            "claims_ingested",
            "Claims committed by new batch submissions",
            registry=self.registry,
        )
        self.batch_claim_count = Histogram(
            "batch_claim_count",
            "Claims per batch submission with a known count",
            buckets=(1, 5, 10, 25, 50, 75, 100),
            registry=self.registry,
        )
        pool_connections = Gauge(
            "abi_db_pool_connections",
            "Current PostgreSQL pool connections",
            ("state",),
            registry=self.registry,
        )
        self.pool_idle = pool_connections.labels(state="idle")
        self.pool_used = pool_connections.labels(state="used")
        Gauge(
            "abi_db_pool_capacity", "PostgreSQL pool capacity", registry=self.registry
        ).set(settings.database_pool_size)

    def observe_batch(self, outcome: object, claim_count: object) -> None:
        if not isinstance(outcome, str) or outcome not in self.batch_submissions:
            outcome = "unclassified"
        self.batch_submissions[outcome].inc()
        if type(claim_count) is int:
            self.batch_claim_count.observe(claim_count)
            if outcome == "created":
                self.claims_ingested.inc(claim_count)

    def _new_provider(self) -> TracerProvider:
        return TracerProvider(
            resource=Resource({"service.name": self.settings.otel_service_name}),
            sampler=ParentBased(
                TraceIdRatioBased(self.settings.otel_traces_sampler_arg)
            ),
            shutdown_on_exit=False,
        )

    def start(self) -> None:
        endpoint = self.settings.otel_exporter_otlp_traces_endpoint
        if endpoint is not None:
            self.provider = self._new_provider()
            self.provider.add_span_processor(
                BatchSpanProcessor(
                    OTLPSpanExporter(endpoint=str(endpoint), timeout=3),
                    export_timeout_millis=3000,
                )
            )

    def shutdown(self) -> None:
        self.provider.shutdown()

    def scrape(self, postgres: Postgres | None) -> bytes:
        idle, used = postgres.pool_counts() if postgres is not None else (0, 0)
        self.pool_idle.set(idle)
        self.pool_used.set(used)
        return generate_latest(self.registry)
