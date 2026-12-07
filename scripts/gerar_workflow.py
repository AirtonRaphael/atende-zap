"""Gera o workflow n8n de um tenant, só com nós visuais (sem nó Code).

Cada tenant tem seu próprio workflow (mesmo app da Meta, mesmo slug), importado
separadamente no n8n. O workflow é escrito aqui, e não exportado do n8n, para
ter ids estáveis, diff legível no git e teste (n8n/test/ avalia as expressões
de cada nó). Depois de mudar este arquivo:

    python scripts/gerar_workflow.py                  # tenant "default" (compat)
    python scripts/gerar_workflow.py --slug=padaria    # workflow do tenant "padaria"
"""
import json
import sys
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
NS = uuid.UUID("5f2b8c1e-8d0a-4c55-9a43-0c9d7e1b2a10")  # ids estáveis entre gerações

WEBHOOK_POST = "Webhook mensagens (POST)"
CREDENCIAL = "API Atendente"  # única credencial do n8n, compartilhada entre todos os workflows
# Atalho para a mensagem da Meta dentro do corpo do webhook
VALOR = "body.entry[0].changes[0].value"


WORKFLOW_ID_DEFAULT = "oVWptNuHaEkQsurj"  # id fixo, mantido por compatibilidade com o teste JS/CI


def _slug_de(argv: list[str]) -> str:
    for a in argv:
        if a == "--slug" and argv.index(a) + 1 < len(argv):
            return argv[argv.index(a) + 1]
        if a.startswith("--slug="):
            return a.split("=", 1)[1]
    return "default"


def workflow_id_para(slug: str) -> str:
    # Mantém o id fixo pro tenant "default" (não quebra teste JS nem CI sem --slug).
    # Outros slugs geram um id uuid5 determinístico: reimportar o mesmo slug
    # atualiza o mesmo workflow; slugs diferentes geram workflows diferentes.
    if slug == "default":
        return WORKFLOW_ID_DEFAULT
    return str(uuid.uuid5(NS, f"workflow-{slug}"))


def destino_para(slug: str) -> Path:
    if slug == "default":
        return RAIZ / "n8n/workflows/atendente-whatsapp.json"
    return RAIZ / f"n8n/workflows/atendente-whatsapp-{slug}.json"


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


def http(nome: str, pos: tuple[int, int], url: str, corpo: dict,
         cabecalhos: dict | None = None, timeout_ms: int = 30000) -> dict:
    """POST à API com a credencial `API Atendente` (header X-API-Key), guardada em
    Credentials do n8n (nunca no JSON). `cabecalhos` vira headers extras."""
    extra = {}
    if cabecalhos:
        extra = {"sendHeaders": True, "headerParameters": {"parameters": [
            {"name": k, "value": v} for k, v in cabecalhos.items()]}}
    return no(nome, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "method": "POST",
        "url": url,
        "authentication": "genericCredentialType",
        "genericAuthType": "httpHeaderAuth",
        "sendBody": True,
        **extra,
        **corpo,
        "options": {"timeout": timeout_ms},
    }, credentials={"httpHeaderAuth": {"id": "", "name": CREDENCIAL}})


def nota(nome: str, pos: tuple[int, int], largura: int, altura: int, texto: str,
         cor: int = 7) -> dict:
    return no(nome, "n8n-nodes-base.stickyNote", 1, pos, {
        "content": texto.strip(), "width": largura, "height": altura, "color": cor,
    })


API = "={{ $env.API_URL }}"
VALIDAR = "API validar assinatura"
VERIFICAR_GET = "Webhook verificação (GET)"

CORPO_RESPOSTA = """={
  "telefone": "{{ $json.telefone }}",
  "texto": {{ JSON.stringify($json.texto) }}
}"""

CORPO_AVISO = (
    """={
  "telefone": "{{ $('""" + VALIDAR + """').first().json.atendente_telefone.replace(/\\D/g, '') }}",
  "texto": {{ JSON.stringify('Cliente ' + $json.telefone + ' pediu atendimento humano.\\n'"""
    """ + $('""" + VALIDAR + """').first().json.painel_url"""
    """ + '/painel/conversas/' + $json.conversa_id) }}
}"""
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
    "={{ ($('" + VALIDAR + "').first().json." + VALOR + ".contacts ?? [])"
    ".find(c => c.wa_id === $json.from)?.profile?.name ?? null }}"
)


def gerar(slug: str = "default") -> dict:
    caminho_webhook = "whatsapp" if slug == "default" else f"whatsapp/{slug}"
    nos = [
        nota("Nota: verificação", (-60, -240), 1000, 420, """
## 1. Verificação do webhook (GET)
Ao cadastrar o webhook, a Meta chama esta URL com `hub.mode`, `hub.verify_token` e
`hub.challenge`. O n8n não conhece o token: ele pergunta à **API**
(`/whatsapp/webhook/verificar`), que compara com o que está em Painel > Configurações.
Se `valido`, devolvemos o challenge (200). Senão, 403.
""", cor=4),
        no(VERIFICAR_GET, "n8n-nodes-base.webhook", 2, (0, 0), {
            "httpMethod": "GET", "path": caminho_webhook, "responseMode": "responseNode", "options": {},
        }, webhookId=_id("webhook-get")),
        http("API verificar token", (240, 0), API + f"/whatsapp/webhook/{slug}/verificar", {
            "specifyBody": "keypair",
            "bodyParameters": {"parameters": [
                {"name": "modo", "value": "={{ $json.query['hub.mode'] }}"},
                {"name": "token", "value": "={{ $json.query['hub.verify_token'] }}"},
            ]},
        }),
        se("Token ok?", (480, 0), [condicao("tok-valido", "={{ $json.valido }}", "true",
                                           tipo="boolean")]),
        responder("Devolver challenge", (740, -100),
                  "={{ $('" + VERIFICAR_GET + "').item.json.query['hub.challenge'] }}", 200),
        responder("Recusar", (740, 100), "Forbidden", 403),

        nota("Nota: mensagens", (-60, 260), 2480, 620, """
## 2. Mensagens recebidas (POST)
1. A Meta recebe 200 na hora (senão reenvia).
2. **API validar assinatura** manda o corpo cru e o header `X-Hub-Signature-256` para a API,
   que confere com o App Secret (guardado cifrado no banco) e devolve `valida`, o `body`
   já lido, o telefone do atendente e a URL do painel. Não bateu = descarta.
3. Eventos de status (entregue, lido) não têm `messages`: param no IF.
4. **Split Out** separa as mensagens, **Edit Fields** monta o pedido da API e o
   **Filter** descarta mensagem sem texto.
5. A API decide (`acao`). O n8n só executa: responde pela API (`/whatsapp/enviar`) e,
   se `transferir`, avisa o atendente do mesmo jeito. Nenhum token da Meta passa pelo n8n.
""", cor=5),
        no(WEBHOOK_POST, "n8n-nodes-base.webhook", 2, (0, 500), {
            "httpMethod": "POST", "path": caminho_webhook, "responseMode": "onReceived",
            "options": {"rawBody": True},
        }, webhookId=_id("webhook-post")),
        http(VALIDAR, (220, 500), API + f"/whatsapp/webhook/{slug}/validar", {
            "contentType": "binaryData",
            "inputDataFieldName": "data",
        }, cabecalhos={"X-Hub-Signature-256": "={{ $json.headers['x-hub-signature-256'] }}"}),
        se("Assinatura ok?", (440, 500), [
            condicao("ass-valida", "={{ $json.valida }}", "true", tipo="boolean"),
        ]),
        se("É mensagem?", (660, 500), [
            condicao("msg-tem", "={{ $json.body?.entry?.[0]?.changes?.[0]?.value?.messages }}",
                     "notEmpty", tipo="array"),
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
        http("API /mensagens", (1540, 500), API + f"/mensagens/{slug}", {
            "specifyBody": "keypair",
            "bodyParameters": {"parameters": [
                {"name": "telefone", "value": "={{ $json.telefone }}"},
                {"name": "nome", "value": "={{ $json.nome }}"},
                {"name": "texto", "value": "={{ $json.texto }}"},
                {"name": "wa_message_id", "value": "={{ $json.wa_message_id }}"},
            ]},
        }, timeout_ms=60000),  # o agente pode levar várias rodadas (prazo total de 45 s)
        se("Tem resposta?", (1760, 420), [
            condicao("resp-responder", "={{ $json.acao }}", "equals", "responder"),
            condicao("resp-transferir", "={{ $json.acao }}", "equals", "transferir"),
        ], combinador="or"),
        http("API enviar resposta", (1980, 420), API + f"/whatsapp/{slug}/enviar", {
            "specifyBody": "json", "jsonBody": CORPO_RESPOSTA,
        }),
        se("Avisar atendente?", (1760, 640), [
            condicao("av-transferir", "={{ $json.acao }}", "equals", "transferir"),
            condicao("av-config", "={{ $('" + VALIDAR + "').first().json.atendente_telefone }}",
                     "notEmpty"),
        ]),
        http("API avisar atendente", (1980, 640), API + f"/whatsapp/{slug}/enviar", {
            "specifyBody": "json", "jsonBody": CORPO_AVISO,
        }),
    ]

    def liga(*destinos_por_saida: list[str]) -> dict:
        return {"main": [[{"node": d, "type": "main", "index": 0} for d in ds]
                         for ds in destinos_por_saida]}

    conexoes = {
        VERIFICAR_GET: liga(["API verificar token"]),
        "API verificar token": liga(["Token ok?"]),
        "Token ok?": liga(["Devolver challenge"], ["Recusar"]),
        WEBHOOK_POST: liga([VALIDAR]),
        VALIDAR: liga(["Assinatura ok?"]),
        "Assinatura ok?": liga(["É mensagem?"], []),
        "É mensagem?": liga(["Separar mensagens"], []),
        "Separar mensagens": liga(["Montar pedido da API"]),
        "Montar pedido da API": liga(["Tem texto?"]),
        "Tem texto?": liga(["API /mensagens"]),
        "API /mensagens": liga(["Tem resposta?", "Avisar atendente?"]),
        "Tem resposta?": liga(["API enviar resposta"], []),
        "Avisar atendente?": liga(["API avisar atendente"], []),
    }
    return {
        # ID fixo por slug: `make n8n-import SLUG=<slug>` atualiza o mesmo workflow
        # daquele tenant em vez de criar uma cópia.
        "id": workflow_id_para(slug),
        "name": "Atendente WhatsApp" if slug == "default" else f"Atendente WhatsApp ({slug})",
        "nodes": nos,
        "connections": conexoes,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "active": False,
    }


def serializar(wf: dict) -> str:
    return json.dumps(wf, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    slug = _slug_de(sys.argv)
    destino = destino_para(slug)
    conteudo = serializar(gerar(slug))
    if "--check" in sys.argv:
        if not destino.exists() or destino.read_text() != conteudo:
            sys.exit(f"workflow desatualizado: rode python scripts/gerar_workflow.py --slug={slug}"
                      if slug != "default" else
                      "workflow desatualizado: rode python scripts/gerar_workflow.py")
        print("workflow em dia")
    else:
        destino.write_text(conteudo)
        print(f"gerado {destino.relative_to(RAIZ)}")
