.PHONY: api ui dev stop test-unit install-hooks

api:
	uv run --locked python scripts/dev.py api

ui:
	npm --prefix ui run dev

dev:
	uv run --locked python scripts/dev.py dev

stop:
	docker compose down

test-unit:
	uv run --locked pytest tests/unit
	npm --prefix ui test

install-hooks:
	git config --local core.hooksPath .githooks
