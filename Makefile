.PHONY: up test lint migrate seed criar-admin verificar-trials tunel workflow n8n-import test-n8n deploy-dev deploy-prod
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
verificar-trials:
	docker compose exec -T api python -m app.scripts.verificar_trials
tunel:
	docker compose --profile tunel up -d tunel && sleep 5 && docker compose logs tunel | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1
SLUG ?= default
workflow:
	python scripts/gerar_workflow.py --slug=$(SLUG)
n8n-import:
ifeq ($(SLUG),default)
	docker compose exec n8n n8n import:workflow --input=/workflows/atendente-whatsapp.json
else
	docker compose exec n8n n8n import:workflow --input=/workflows/atendente-whatsapp-$(SLUG).json
endif
deploy-dev:
	scripts/deploy.sh dev
deploy-prod:
	scripts/deploy.sh prod
