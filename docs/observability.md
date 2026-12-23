# Observability

## Local stack

With Docker running, start the optional services in one terminal and the API in another.

```sh
make observability
OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:4318/v1/traces make api
```

Use `make dev` in place of `make api` to run the UI too. On native Linux Docker, run the launcher with `UVICORN_HOST=0.0.0.0` so Prometheus can reach the API through Docker's host gateway. This listens on every host IPv4 interface. Use it on a trusted development machine or restrict inbound port 8000 with the host firewall.

If port 4318 is occupied, run `TEMPO_OTLP_PORT=14318 make observability` and set `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:14318/v1/traces` when starting the API.

Generate traffic with `curl http://127.0.0.1:8000/api/v1/health/ready`. Prometheus scrapes `host.docker.internal:8000/metrics` every five seconds. Request rates and latency need successive scrapes to appear.

- Open the [ABI API dashboard](http://127.0.0.1:3000/d/abi-api) in Grafana. A fresh Grafana volume starts with the default `admin` username and `admin` password and prompts you to change the password.
- Check [Prometheus targets](http://127.0.0.1:9090/targets) to verify the API scrape.
- Copy a request's `trace_id` from its JSON completion log and look it up in Grafana **Explore** using **Tempo**, or query it at `http://127.0.0.1:3200/api/traces/<trace_id>`. Allow a few seconds for the exporter to send the batch.

Stop the foreground launcher with Ctrl+C and run `make stop` to remove the Compose containers while preserving their named data volumes.

## Deploying telemetry

- Keep Uvicorn's access log disabled with `--no-access-log` so the structured completion log is the request record. It records method, route template, status, duration, request ID, and trace and span IDs when available. API liveness and readiness probes count as request traffic under their route templates. Filter their routes out of traffic queries when needed. The `/metrics` endpoint is excluded from request telemetry. A cancellation before response headers uses synthetic status `499` in telemetry so it stays out of the HTTP 5xx rate. After headers, telemetry keeps the sent status and records the cancellation in `error_type`. The completion log omits request bodies, query strings, and credentials. Apply your production log handling to Uvicorn error diagnostics and tracebacks as well.
- Metrics default to enabled in `local` and `test`, and disabled in `staging` and `production`. Set `METRICS_ENABLED=true` to enable `/metrics` for deployment scrapes. Keep it off public ingress and allow only the private scrape path. Run one API process per container and discover and scrape each container separately. Aggregate across replicas in PromQL.
- Set `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` to a full OTLP/HTTP traces URL, including `/v1/traces` for a standard receiver. Use a private HTTPS endpoint or a trusted in-network collector. Leaving the endpoint unset disables network trace export. Set `OTEL_SERVICE_NAME` to identify the service and `OTEL_TRACES_SAMPLER_ARG` to the desired root sampling ratio between 0 and 1. The default ratio is 1. Parent-based sampling preserves upstream decisions when propagating W3C trace context.

## Batch ingestion metrics

- `batch_submissions_total` counts POST submissions by outcome. The fixed labels are `created`, `replayed`, `malformed_json`, `payload_too_large`, `unsupported_media_type`, `validation_error`, `duplicate_claims`, `idempotency_key_conflict`, `database_unavailable`, `internal_error`, `cancelled`, and `unclassified`. Trailing-slash redirects are excluded. The outcome records a completed write even if response construction later fails. HTTP telemetry still records the response status.
- `claims_ingested_total` counts claims in newly committed batches. Replays and rolled-back submissions leave it unchanged.
- `batch_claim_count` records the size of each submission that reaches the route with a validated request schema. This includes replays and failures after schema validation. Early rejections leave the histogram unchanged.

Scrape `/metrics` after submitting, replaying, or rejecting a batch to see the outcome counters alongside `batch_claim_count_count` and `batch_claim_count_sum`. Each API process tracks its own counters from startup.

Claim payloads, names, document text, policy and claim identifiers, idempotency keys, SQL parameters, and database error details are omitted from telemetry. Business error logs record only the exception's type.

The local configuration lives under `observability/`. [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/) · [Prometheus configuration](https://prometheus.io/docs/prometheus/3.5/configuration/configuration/) · [Tempo local storage and receivers](https://github.com/grafana/tempo/blob/v2.9.0/example/docker-compose/local/tempo.yaml)
