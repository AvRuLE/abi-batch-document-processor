.PHONY: api ui dev stop

api:
	uv run --locked python scripts/dev.py api

ui:
	npm --prefix ui run dev

dev:
	uv run --locked python scripts/dev.py dev

stop:
	docker compose down
