"""Gera n8n/workflows/atendente-whatsapp.json, só com nós visuais (sem nó Code).

O workflow é escrito aqui, e não exportado do n8n, para ter ids estáveis, diff
legível no git e teste (n8n/test/ avalia as expressões de cada nó). Depois de
mudar este arquivo:

    python scripts/gerar_workflow.py
"""
import json
import sys
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DESTINO = RAIZ / "n8n/workflows/atendente-whatsapp.json"
NS = uuid.UUID("5f2b8c1e-8d0a-4c55-9a43-0c9d7e1b2a10")  # ids estáveis entre gerações

WEBHOOK_POST = "Webhook mensagens (POST)"
# Atalho para a mensagem da Meta dentro do corpo do webhook
VALOR = "body.entry[0].changes[0].value"


def _id(nome: str) -> str:
    return str(uuid.uuid5(NS, nome))


def no(nome: str, tipo: str, versao: float, pos: tuple[int, int], params: dict, **extra) -> dict:
    return {
        "id": _id(nome), "name": nome, "type": tipo, "typeVersion": versao,
        "position": list(pos), "parameters": params, **extra,
    }


def condicao(nome: str, esquerda: str, operacao: str, direita: str = "",
             tipo: str = "string") -> dict:
    cond = {
        "id": _id(nome),
        "leftValue": esquerda,
        "rightValue": direita,
        "operator": {"type": tipo, "operation": operacao},
    }
    if operacao in ("notEmpty", "empty", "true", "false", "exists", "notExists"):
        cond["operator"]["singleValue"] = True
    return cond


def se(nome: str, pos: tuple[int, int], condicoes: list[dict], combinador: str = "and") -> dict:
    return no(nome, "n8n-nodes-base.if", 2, pos, {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
            "conditions": condicoes,
            "combinator": combinador,
        },
        "options": {},
    })


def responder(nome: str, pos: tuple[int, int], corpo: str, codigo: int) -> dict:
    return no(nome, "n8n-nodes-base.respondToWebhook", 1.1, pos, {
        "respondWith": "text", "responseBody": corpo, "options": {"responseCode": codigo},
    })


def http(nome: str, pos: tuple[int, int], url: str, credencial: str, corpo: dict) -> dict:
    """POST com autenticação por header guardada em Credentials do n8n (nunca no JSON)."""
    return no(nome, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "method": "POST",
        "url": url,
        "authentication": "genericCredentialType",
        "genericAuthType": "httpHeaderAuth",
        "sendBody": True,
        **corpo,
        "options": {"timeout": 30000},
    }, credentials={"httpHeaderAuth": {"id": "", "name": credencial}})


def nota(nome: str, pos: tuple[int, int], largura: int, altura: int, texto: str,
         cor: int = 7) -> dict:
    return no(nome, "n8n-nodes-base.stickyNote", 1, pos, {
        "content": texto.strip(), "width": largura, "height": altura, "color": cor,
    })


CORPO_WHATSAPP = """={
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "{{ $json.telefone }}",
  "type": "text",
  "text": { "preview_url": false, "body": {{ JSON.stringify($json.texto) }} }
}"""

CORPO_AVISO = (
    """={
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "{{ $env.ATENDENTE_TELEFONE.replace(/\\D/g, '') }}",
  "type": "text",
  "text": {
    "preview_url": false,
    "body": {{ JSON.stringify('Cliente ' + $json.telefone + ' pediu atendimento humano.\\n'"""
    """ + ($env.PAINEL_URL || '') + '/painel/conversas/' + $json.conversa_id) }}
  }
}"""
)

URL_META = (
    "=https://graph.facebook.com/{{ $env.WHATSAPP_API_VERSION }}"
    "/{{ $env.WHATSAPP_PHONE_NUMBER_ID }}/messages"
)

# Texto que vai para a API conforme o tipo da mensagem da Meta
TEXTO_POR_TIPO = (
    "={{ ($json.type === 'text' ? $json.text.body"
    " : $json.type === 'interactive'"
    " ? ($json.interactive.button_reply?.title ?? $json.interactive.list_reply?.title ?? '')"
    " : $json.type === 'button' ? $json.button.text"
    " : '(cliente enviou ' + $json.type + ' não suportada)').trim() }}"
)

NOME_DO_CONTATO = (
    "={{ ($('" + WEBHOOK_POST + "').first().json." + VALOR + ".contacts ?? [])"
    ".find(c => c.wa_id === $json.from)?.profile?.name ?? null }}"
)


def gerar() -> dict:
    nos = [
        nota("Nota: verificação", (-60, -240), 900, 420, """
## 1. Verificação do webhook (GET)
Na hora de cadastrar o webhook, a Meta chama esta URL com `hub.verify_token` e
`hub.challenge`. Se o token bater com `WHATSAPP_VERIFY_TOKEN`, devolvemos o
challenge e a Meta aceita o cadastro. Senão, 403.
""", cor=4),
        no("Webhook verificação (GET)", "n8n-nodes-base.webhook", 2, (0, 0), {
            "httpMethod": "GET", "path": "whatsapp", "responseMode": "responseNode", "options": {},
        }, webhookId=_id("webhook-get")),
        se("Token ok?", (240, 0), [
            condicao("tok-modo", "={{ $json.query['hub.mode'] }}", "equals", "subscribe"),
            condicao("tok-config", "={{ $env.WHATSAPP_VERIFY_TOKEN }}", "notEmpty"),
            condicao("tok-igual", "={{ $json.query['hub.verify_token'] }}", "equals",
                     "={{ $env.WHATSAPP_VERIFY_TOKEN }}"),
        ]),
        responder("Devolver challenge", (500, -100), "={{ $json.query['hub.challenge'] }}", 200),
        responder("Recusar", (500, 100), "Forbidden", 403),

        nota("Nota: mensagens", (-60, 260), 2260, 620, """
## 2. Mensagens recebidas (POST)
1. A Meta recebe 200 na hora (senão reenvia).
2. **Crypto** recalcula o HMAC do corpo cru com o App Secret e o **IF** compara com
   `X-Hub-Signature-256`. Não bateu = não veio da Meta, descarta.
3. Eventos de status (entregue, lido) não têm `messages`: param no IF.
4. **Split Out** separa as mensagens, **Edit Fields** monta o pedido da API e o
   **Filter** descarta mensagem sem texto.
5. A API decide (`acao`). O n8n só executa: responde e, se `transferir`, avisa o atendente.
""", cor=5),
        no(WEBHOOK_POST, "n8n-nodes-base.webhook", 2, (0, 500), {
            "httpMethod": "POST", "path": "whatsapp", "responseMode": "onReceived",
            "options": {"rawBody": True},
        }, webhookId=_id("webhook-post")),
        no("Calcular assinatura", "n8n-nodes-base.crypto", 1, (220, 500), {
            "action": "hmac",
            "type": "SHA256",
            "binaryData": True,
            "binaryPropertyName": "data",
            "value": "",
            "dataPropertyName": "assinatura_calculada",
            "secret": "={{ $env.WHATSAPP_APP_SECRET }}",
            "encoding": "hex",
        }),
        se("Assinatura ok?", (440, 500), [
            condicao("ass-config", "={{ $env.WHATSAPP_APP_SECRET }}", "notEmpty"),
            condicao("ass-igual", "={{ 'sha256=' + $json.assinatura_calculada }}", "equals",
                     "={{ $json.headers['x-hub-signature-256'] }}"),
        ]),
        se("É mensagem?", (660, 500), [
            condicao("msg-tem", "={{ ($json." + VALOR + ".messages ?? []).length }}", "gt",
                     "0", tipo="number"),
        ]),
        no("Separar mensagens", "n8n-nodes-base.splitOut", 1, (880, 500), {
            "fieldToSplitOut": VALOR + ".messages",
            "include": "noOtherFields",
            "options": {},
        }),
        no("Montar pedido da API", "n8n-nodes-base.set", 3.4, (1100, 500), {
            "mode": "manual",
            "assignments": {"assignments": [
                {"id": _id("set-tel"), "name": "telefone", "type": "string",
                 "value": "={{ $json.from.replace(/\\D/g, '') }}"},
                {"id": _id("set-nome"), "name": "nome", "type": "string",
                 "value": NOME_DO_CONTATO},
                {"id": _id("set-texto"), "name": "texto", "type": "string",
                 "value": TEXTO_POR_TIPO},
                {"id": _id("set-wamid"), "name": "wa_message_id", "type": "string",
                 "value": "={{ $json.id }}"},
            ]},
            "includeOtherFields": False,
            "options": {},
        }),
        no("Tem texto?", "n8n-nodes-base.filter", 2, (1320, 500), {
            "conditions": {
                "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
                "conditions": [condicao("filtro-texto", "={{ $json.texto }}", "notEmpty")],
                "combinator": "and",
            },
            "options": {},
        }),
        http("API /mensagens", (1540, 500), "={{ $env.API_URL }}/mensagens", "API Atendente", {
            "specifyBody": "keypair",
            "bodyParameters": {"parameters": [
                {"name": "telefone", "value": "={{ $json.telefone }}"},
                {"name": "nome", "value": "={{ $json.nome }}"},
                {"name": "texto", "value": "={{ $json.texto }}"},
                {"name": "wa_message_id", "value": "={{ $json.wa_message_id }}"},
            ]},
        }),
        se("Tem resposta?", (1760, 420), [
            condicao("resp-responder", "={{ $json.acao }}", "equals", "responder"),
            condicao("resp-transferir", "={{ $json.acao }}", "equals", "transferir"),
        ], combinador="or"),
        http("Enviar resposta", (1980, 420), URL_META, "WhatsApp Cloud API", {
            "specifyBody": "json", "jsonBody": CORPO_WHATSAPP,
        }),
        se("Avisar atendente?", (1760, 640), [
            condicao("av-transferir", "={{ $json.acao }}", "equals", "transferir"),
            condicao("av-config", "={{ $env.ATENDENTE_TELEFONE }}", "notEmpty"),
        ]),
        http("Enviar aviso", (1980, 640), URL_META, "WhatsApp Cloud API", {
            "specifyBody": "json", "jsonBody": CORPO_AVISO,
        }),
    ]

    def liga(*destinos_por_saida: list[str]) -> dict:
        return {"main": [[{"node": d, "type": "main", "index": 0} for d in ds]
                         for ds in destinos_por_saida]}

    conexoes = {
        "Webhook verificação (GET)": liga(["Token ok?"]),
        "Token ok?": liga(["Devolver challenge"], ["Recusar"]),
        WEBHOOK_POST: liga(["Calcular assinatura"]),
        "Calcular assinatura": liga(["Assinatura ok?"]),
        "Assinatura ok?": liga(["É mensagem?"], []),
        "É mensagem?": liga(["Separar mensagens"], []),
        "Separar mensagens": liga(["Montar pedido da API"]),
        "Montar pedido da API": liga(["Tem texto?"]),
        "Tem texto?": liga(["API /mensagens"]),
        "API /mensagens": liga(["Tem resposta?", "Avisar atendente?"]),
        "Tem resposta?": liga(["Enviar resposta"], []),
        "Avisar atendente?": liga(["Enviar aviso"], []),
    }
    return {
        "name": "Atendente WhatsApp",
        "nodes": nos,
        "connections": conexoes,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "active": False,
    }


def serializar(wf: dict) -> str:
    return json.dumps(wf, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    conteudo = serializar(gerar())
    if "--check" in sys.argv:
        if DESTINO.read_text() != conteudo:
            sys.exit("workflow desatualizado: rode python scripts/gerar_workflow.py")
        print("workflow em dia")
    else:
        DESTINO.write_text(conteudo)
        print(f"gerado {DESTINO.relative_to(RAIZ)}")
