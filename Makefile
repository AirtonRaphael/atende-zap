.PHONY: up test lint migrate seed criar-admin tunel workflow n8n-import test-n8n
up:
	docker compose up --build
test: test-n8n
	pytest
test-n8n:
	node --test n8n/test/
lint:
	ruff check .
migrate:
	docker compose exec api alembic upgrade head
seed:
	docker compose exec api python -m app.seed
criar-admin:
	docker compose exec api python -m app.scripts.criar_admin
tunel:
	docker compose --profile tunel up -d tunel && sleep 5 && docker compose logs tunel | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1
workflow:
	python scripts/gerar_workflow.py
n8n-import:
	docker compose exec n8n n8n import:workflow --input=/workflows/atendente-whatsapp.json
