.PHONY: api ui dev migrate migration migration-check observability stop test-unit install-hooks

api:
	uv run --locked python scripts/dev.py api

ui:
	npm --prefix ui run dev

dev:
	uv run --locked python scripts/dev.py dev

migrate:
	uv run --locked alembic upgrade head

migration:
	$(if $(strip $(message)),,$(error Usage: make migration message="Describe the schema change"))
	uv run --locked alembic revision --autogenerate -m "$$message"

migration-check:
	uv run --locked alembic check

observability:
	docker compose --profile observability up -d --wait prometheus tempo grafana

stop:
	docker compose --profile observability down

test-unit:
	uv run --locked pytest tests/unit
	npm --prefix ui test

install-hooks:
	git config --local core.hooksPath .githooks
