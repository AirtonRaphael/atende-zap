#!/usr/bin/env bash
# Compila app/static/painel.css a partir de app/static/src/input.css usando o
# binário standalone do Tailwind (.bin/tailwindcss). Sem Node/npm necessário.
#
# Primeira vez: baixe o binário (ajuste o nome pro seu SO/arquitetura, veja
# https://github.com/tailwindlabs/tailwindcss/releases/latest):
#   mkdir -p .bin
#   curl -sL https://github.com/tailwindlabs/tailwindcss/releases/latest/download/tailwindcss-linux-x64 -o .bin/tailwindcss
#   chmod +x .bin/tailwindcss
set -euo pipefail
cd "$(dirname "$0")/.."

BIN=".bin/tailwindcss"
if [ ! -x "$BIN" ]; then
  echo "Binário não encontrado em $BIN. Veja o cabeçalho deste script." >&2
  exit 1
fi

MODE="${1:-build}" # build | watch
if [ "$MODE" = "watch" ]; then
  "$BIN" -i app/static/src/input.css -o app/static/painel.css --watch
else
  "$BIN" -i app/static/src/input.css -o app/static/painel.css --minify
fi
