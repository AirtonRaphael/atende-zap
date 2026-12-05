"""Gera n8n/workflows/atendente-whatsapp.json a partir de n8n/src/whatsapp.js.

A lógica JS fica num arquivo testável (node --test); este script embute as
funções nos nós Code do n8n. Rode depois de mudar o JS:

    python scripts/gerar_workflow.py
"""
import json
import re
import sys
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
FONTE = RAIZ / "n8n/src/whatsapp.js"
DESTINO = RAIZ / "n8n/workflows/atendente-whatsapp.json"
NS = uuid.UUID("5f2b8c1e-8d0a-4c55-9a43-0c9d7e1b2a10")  # ids estáveis entre gerações


def biblioteca() -> str:
    js = FONTE.read_text()
    js = re.sub(r"// EXPORT-INICIO.*?// EXPORT-FIM\n?", "", js, flags=re.S)
    return js.strip() + "\n\n"


def _id(nome: str) -> str:
    return str(uuid.uuid5(NS, nome))


def no(nome: str, tipo: str, versao: float, pos: tuple[int, int], params: dict, **extra) -> dict:
    return {
        "id": _id(nome), "name": nome, "type": tipo, "typeVersion": versao,
        "position": list(pos), "parameters": params, **extra,
    }


def code(nome: str, pos: tuple[int, int], corpo: str) -> dict:
    return no(nome, "n8n-nodes-base.code", 2, pos, {"jsCode": biblioteca() + corpo.strip()})


def se(nome: str, pos: tuple[int, int], expressao: str) -> dict:
    return no(nome, "n8n-nodes-base.if", 2, pos, {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
            "conditions": [{
                "id": _id(nome + "-cond"),
                "leftValue": "={{ " + expressao + " }}",
                "rightValue": "",
                "operator": {"type": "boolean", "operation": "true", "singleValue": True},
            }],
            "combinator": "and",
        },
        "options": {},
    })


def responder(nome: str, pos: tuple[int, int], corpo: str, codigo: int) -> dict:
    return no(nome, "n8n-nodes-base.respondToWebhook", 1.1, pos, {
        "respondWith": "text", "responseBody": corpo, "options": {"responseCode": codigo},
    })


def http_post(nome: str, pos: tuple[int, int], url: str, cabecalhos: dict[str, str]) -> dict:
    return no(nome, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "method": "POST",
        "url": url,
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [{"name": k, "value": v} for k, v in cabecalhos.items()]
        },
        "sendBody": True,
        "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify($json) }}",
        "options": {"timeout": 30000},
    })


URL_META = (
    "=https://graph.facebook.com/{{ $env.WHATSAPP_API_VERSION }}"
    "/{{ $env.WHATSAPP_PHONE_NUMBER_ID }}/messages"
)
AUTH_META = {"Authorization": "=Bearer {{ $env.WHATSAPP_TOKEN }}"}


def gerar() -> dict:
    nos = [
        # --- verificação do webhook (GET) ---
        no("Webhook verificação (GET)", "n8n-nodes-base.webhook", 2, (0, 0), {
            "httpMethod": "GET", "path": "whatsapp", "responseMode": "responseNode", "options": {},
        }, webhookId=_id("webhook-get")),
        code("Checar verify token", (220, 0), """
const r = verificarDesafio($input.first().json.query, $env.WHATSAPP_VERIFY_TOKEN);
return [{ json: r }];
"""),
        se("Token ok?", (440, 0), "$json.ok"),
        responder("Devolver challenge", (660, -100), "={{ $json.challenge }}", 200),
        responder("Recusar", (660, 100), "Forbidden", 403),

        # --- mensagens recebidas (POST) ---
        no("Webhook mensagens (POST)", "n8n-nodes-base.webhook", 2, (0, 400), {
            "httpMethod": "POST", "path": "whatsapp", "responseMode": "onReceived",
            "options": {"rawBody": True},
        }, webhookId=_id("webhook-post")),
        code("Validar assinatura e normalizar", (220, 400), """
// Assinatura inválida: descarta em silêncio (a Meta já recebeu 200).
const saida = [];
const itens = $input.all();
for (let i = 0; i < itens.length; i++) {
  const cru = await this.helpers.getBinaryDataBuffer(i, 'data');
  const cabecalhos = itens[i].json.headers || {};
  if (!assinaturaValida(cru, cabecalhos['x-hub-signature-256'], $env.WHATSAPP_APP_SECRET)) {
    continue;
  }
  for (const m of normalizar(JSON.parse(cru.toString('utf8')))) saida.push({ json: m });
}
return saida;
"""),
        http_post(
            "API /mensagens", (440, 400), "={{ $env.API_URL }}/mensagens",
            {"X-API-Key": "={{ $env.API_TOKEN }}"},
        ),
        se("Tem resposta?", (660, 300), "['responder', 'transferir'].includes($json.acao)"),
        code("Montar resposta", (880, 300), """
return $input.all().map((i) => ({ json: mensagemTexto(i.json.telefone, i.json.texto) }));
"""),
        http_post("Enviar resposta", (1100, 300), URL_META, AUTH_META),
        se("Transferiu?", (660, 520), "$json.acao === 'transferir'"),
        code("Montar aviso ao atendente", (880, 520), """
// Sem ATENDENTE_TELEFONE, não avisa. Pela regra da Meta, o atendente precisa
// ter falado com o número nas últimas 24h (fora disso, só template aprovado).
const destino = ($env.ATENDENTE_TELEFONE || '').replace(/\\D/g, '');
if (!destino) return [];
return $input.all().map((i) => ({
  json: mensagemTexto(
    destino,
    `Cliente ${i.json.telefone} pediu atendimento humano.\\n` +
      `${$env.PAINEL_URL || ''}/painel/conversas/${i.json.conversa_id}`,
  ),
}));
"""),
        http_post("Enviar aviso", (1100, 520), URL_META, AUTH_META),
    ]

    def liga(*destinos_por_saida: list[str]) -> dict:
        return {"main": [[{"node": d, "type": "main", "index": 0} for d in ds]
                         for ds in destinos_por_saida]}

    conexoes = {
        "Webhook verificação (GET)": liga(["Checar verify token"]),
        "Checar verify token": liga(["Token ok?"]),
        "Token ok?": liga(["Devolver challenge"], ["Recusar"]),
        "Webhook mensagens (POST)": liga(["Validar assinatura e normalizar"]),
        "Validar assinatura e normalizar": liga(["API /mensagens"]),
        "API /mensagens": liga(["Tem resposta?", "Transferiu?"]),
        "Tem resposta?": liga(["Montar resposta"], []),
        "Montar resposta": liga(["Enviar resposta"]),
        "Transferiu?": liga(["Montar aviso ao atendente"], []),
        "Montar aviso ao atendente": liga(["Enviar aviso"]),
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
