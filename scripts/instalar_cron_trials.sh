#!/usr/bin/env bash
# Instala no crontab do usuário atual a verificação diária de trials (suspende quem venceu,
# loga quem vence em 1 dia — ver app/scripts/verificar_trials.py e docs/deploy.md).
# Idempotente: rodar de novo substitui a entrada antiga em vez de duplicar.
#
# Uso:
#   scripts/instalar_cron_trials.sh                # todo dia às 8h
#   scripts/instalar_cron_trials.sh "0 9 * * *"    # horário customizado (expressão cron)
set -euo pipefail

cd "$(dirname "$0")/.."
DIR="$(pwd)"
HORARIO="${1:-0 8 * * *}"
LOG="/var/log/atende-trials.log"
MARCA="# atende: verificar-trials"
LINHA="$HORARIO cd $DIR && make verificar-trials >> $LOG 2>&1 $MARCA"

ATUAL="$(crontab -l 2>/dev/null | grep -v "verificar-trials\|verificar_trials" || true)"

{
  echo "$ATUAL"
  echo "$LINHA"
} | grep -v '^$' | crontab -

echo "Crontab instalado:"
crontab -l | grep -F "$MARCA"
echo
echo "Log em: $LOG — confira que o usuário que roda o cron tem permissão de escrever lá" \
  "(ex.: sudo touch $LOG && sudo chown \$USER $LOG), ou troque o caminho passando outro" \
  "horário/editando o script."
