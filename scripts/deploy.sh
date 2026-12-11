#!/usr/bin/env bash
# Deploy automatizado (dev ou prod): builda a imagem, sobe os containers e aplica as
# migrations. Não automatiza escolha de hosting/VPS nem reverse proxy/TLS — isso fica
# por conta de quem hospeda.
#
# Uso:
#   scripts/deploy.sh dev
#   scripts/deploy.sh prod
set -euo pipefail

uso() {
  echo "Uso: scripts/deploy.sh {dev|prod}" >&2
  exit 1
}

MODO="${1:-}"
[ "$MODO" = "dev" ] || [ "$MODO" = "prod" ] || uso

esperar_postgres() {
  local compose_args=("$@")
  echo "Esperando o Postgres ficar saudável..."
  local tentativas=0
  until docker compose "${compose_args[@]}" exec -T postgres pg_isready -U atende >/dev/null 2>&1; do
    tentativas=$((tentativas + 1))
    if [ "$tentativas" -ge 30 ]; then
      echo "Erro: Postgres não ficou saudável a tempo (30 tentativas)." >&2
      exit 1
    fi
    sleep 2
  done
  echo "Postgres OK."
}

if [ "$MODO" = "dev" ]; then
  if [ ! -f .env ]; then
    echo "Não achei .env: copiando de .env.example."
    cp .env.example .env
    echo "Preencha API_TOKEN, CONFIG_CHAVE e JWT_CHAVE no .env antes de rodar de novo." >&2
    exit 1
  fi

  docker compose up -d --build
  esperar_postgres
  docker compose exec -T api alembic upgrade head

  echo
  echo "Deploy de dev concluído."
  echo "Primeira vez? Rode: make criar-admin"
  echo "Painel: http://localhost:8000/login"

elif [ "$MODO" = "prod" ]; then
  if [ ! -f .env ]; then
    echo "Erro: .env não existe. Crie um .env de produção (não copie o de dev)." >&2
    exit 1
  fi

  if grep -qE '^JWT_COOKIE_SECURE=false' .env; then
    echo "=============================================================" >&2
    echo "AVISO DE SEGURANÇA: JWT_COOKIE_SECURE=false no .env de produção." >&2
    echo "Isso manda o cookie de sessão sem HTTPS. Só continue se você tiver" >&2
    echo "certeza do seu setup (ex.: proxy TLS terminando antes e repassando" >&2
    echo "em texto claro só numa rede interna confiável)." >&2
    echo "=============================================================" >&2
    read -r -p "Continuar mesmo assim? [s/N] " resposta
    case "$resposta" in
      [sS]|[sS][iI][mM]) ;;
      *) echo "Abortado."; exit 1 ;;
    esac
  fi

  docker compose -f docker-compose.prod.yml build api
  # `up -d` recria o container `api` com a imagem nova construída acima (o compose detecta
  # que a imagem mudou); não é preciso um restart manual separado.
  docker compose -f docker-compose.prod.yml up -d
  esperar_postgres -f docker-compose.prod.yml
  docker compose -f docker-compose.prod.yml exec -T api alembic upgrade head

  echo
  echo "Deploy de prod concluído."
  echo "Falta configurar um reverse proxy com TLS na frente (nginx/Caddy/Traefik) —"
  echo "fora do escopo deste script."
  echo "Primeira vez? Rode: docker compose -f docker-compose.prod.yml exec api python -m app.scripts.criar_admin"
fi
