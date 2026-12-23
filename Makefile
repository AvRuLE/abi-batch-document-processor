.PHONY: api ui dev migrate observability stop test-unit install-hooks

api:
	uv run --locked python scripts/dev.py api

ui:
	npm --prefix ui run dev

dev:
	uv run --locked python scripts/dev.py dev

migrate:
	uv run --locked alembic upgrade head

observability:
	docker compose --profile observability up -d --wait prometheus tempo grafana

stop:
	docker compose --profile observability down

test-unit:
	uv run --locked pytest tests/unit
	npm --prefix ui test

install-hooks:
	git config --local core.hooksPath .githooks
