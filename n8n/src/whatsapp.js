// Lógica do webhook da Meta (WhatsApp Cloud API), usada nos nós Code do n8n.
// Mantida aqui para ter teste (node --test). scripts/gerar_workflow.py
// embute estas funções no workflow; o bloco de export abaixo é removido.

const crypto = require('crypto');

// GET de verificação: a Meta manda hub.mode, hub.verify_token e hub.challenge.
function verificarDesafio(query, tokenEsperado) {
  const q = query || {};
  const ok =
    Boolean(tokenEsperado) &&
    q['hub.mode'] === 'subscribe' &&
    q['hub.verify_token'] === tokenEsperado;
  return { ok, challenge: ok ? String(q['hub.challenge'] ?? '') : '' };
}

// POST: header X-Hub-Signature-256 = "sha256=" + HMAC-SHA256(corpo cru, app secret).
function assinaturaValida(corpoCru, cabecalho, appSecret) {
  if (!appSecret || typeof cabecalho !== 'string' || !cabecalho.startsWith('sha256=')) {
    return false;
  }
  const recebido = Buffer.from(cabecalho.slice('sha256='.length), 'hex');
  const esperado = crypto.createHmac('sha256', appSecret).update(corpoCru).digest();
  return recebido.length === esperado.length && crypto.timingSafeEqual(recebido, esperado);
}

function textoDaMensagem(msg) {
  switch (msg.type) {
    case 'text':
      return msg.text?.body ?? '';
    case 'button':
      return msg.button?.text ?? '';
    case 'interactive': {
      const i = msg.interactive ?? {};
      return i.button_reply?.title ?? i.list_reply?.title ?? '';
    }
    default:
      // áudio, imagem, figurinha etc. ficam fora do MVP: a API trata como pergunta sem FAQ
      return `(cliente enviou ${msg.type || 'mensagem'} não suportada)`;
  }
}

// Payload da Meta -> lista de { telefone, nome, texto, wa_message_id } para POST /mensagens.
// Ignora eventos de status (entregue, lido) e mensagens sem texto aproveitável.
function normalizar(corpo) {
  const saida = [];
  if (!corpo || corpo.object !== 'whatsapp_business_account') return saida;
  for (const entry of corpo.entry ?? []) {
    for (const change of entry.changes ?? []) {
      if (change.field !== 'messages') continue;
      const valor = change.value ?? {};
      const nomes = Object.fromEntries(
        (valor.contacts ?? []).map((c) => [c.wa_id, c.profile?.name ?? null]),
      );
      for (const msg of valor.messages ?? []) {
        const texto = textoDaMensagem(msg).trim().slice(0, 4096);
        if (!msg.id || !msg.from || !texto) continue;
        saida.push({
          telefone: String(msg.from).replace(/\D/g, ''),
          nome: nomes[msg.from] ?? null,
          texto,
          wa_message_id: msg.id,
        });
      }
    }
  }
  return saida;
}

// Corpo do POST /{phone-number-id}/messages da Cloud API.
function mensagemTexto(telefone, texto) {
  return {
    messaging_product: 'whatsapp',
    recipient_type: 'individual',
    to: telefone,
    type: 'text',
    text: { preview_url: false, body: texto },
  };
}

// EXPORT-INICIO
module.exports = { verificarDesafio, assinaturaValida, normalizar, mensagemTexto, textoDaMensagem };
// EXPORT-FIM
