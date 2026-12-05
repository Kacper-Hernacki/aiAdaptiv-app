.PHONY: sync test lint fmt db up down initdb

sync:
	uv sync

test:
	uv run pytest

lint:
	uv run ruff check

fmt:
	uv run ruff format
	uv run ruff check --fix

# Postgres only (port 5433), for the database tests.
db:
	docker compose up -d db

up:
	docker compose up --build

down:
	docker compose down

initdb:
	uv run aiadaptiv initdb
