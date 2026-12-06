#!/usr/bin/env bash
# Simula a Meta mandando uma mensagem de WhatsApp para o webhook do n8n.
# Monta o mesmo JSON que a Meta manda, assina com o App Secret (variável SECRET) e faz o POST.
#
# Uso (SECRET é obrigatório: o App Secret salvo em Painel > Configurações; não fica mais no .env):
#   SECRET=meu-app-secret scripts/simular_webhook.sh "que horas abre?"
#   SECRET=... scripts/simular_webhook.sh "atendente" 5511988887777 "Maria"
#   SECRET=... URL=http://localhost:5678/webhook-test/whatsapp scripts/simular_webhook.sh "oi"
#   SECRET=errado scripts/simular_webhook.sh "oi"     # testa assinatura inválida
set -euo pipefail

TEXTO="${1:?informe o texto da mensagem}"
TELEFONE="${2:-5511999990000}"
NOME="${3:-Cliente Teste}"
URL="${URL:-http://localhost:5678/webhook/whatsapp}"

SECRET="${SECRET:?informe o App Secret: SECRET=... scripts/simular_webhook.sh \"texto\" (o mesmo de Painel > Configurações)}"

# id único por mensagem: a API ignora wa_message_id repetido (idempotência)
WAMID="wamid.SIMULADO$(date +%s%N)"

PAYLOAD=$(cat <<JSON
{"object":"whatsapp_business_account","entry":[{"id":"0","changes":[{"field":"messages","value":{"messaging_product":"whatsapp","metadata":{"display_phone_number":"15550000000","phone_number_id":"0"},"contacts":[{"profile":{"name":"$NOME"},"wa_id":"$TELEFONE"}],"messages":[{"from":"$TELEFONE","id":"$WAMID","timestamp":"$(date +%s)","type":"text","text":{"body":"$TEXTO"}}]}}]}]}
JSON
)

# Mesma conta que a Meta faz: HMAC-SHA256 do corpo exato, com o App Secret como chave
ASSINATURA="sha256=$(printf '%s' "$PAYLOAD" | openssl dgst -sha256 -hmac "$SECRET" | awk '{print $NF}')"

echo "POST $URL"
echo "wa_message_id: $WAMID"
echo "X-Hub-Signature-256: $ASSINATURA"
curl -sS -X POST "$URL" \
  -H "Content-Type: application/json" \
  -H "X-Hub-Signature-256: $ASSINATURA" \
  --data-binary "$PAYLOAD"
echo
