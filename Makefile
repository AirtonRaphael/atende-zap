.PHONY: up test lint migrate seed
up:
	docker compose up --build
test:
	pytest
lint:
	ruff check .
migrate:
	docker compose exec api alembic upgrade head
seed:
	docker compose exec api python -m app.seed
