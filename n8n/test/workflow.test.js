// Testa o workflow gerado sem subir o n8n: avalia as expressões {{ }} de cada nó
// com dados simulados e reproduz o caminho de um item pelos nós.
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const wf = JSON.parse(
  fs.readFileSync(path.join(__dirname, '../workflows/atendente-whatsapp.json'), 'utf8'),
);
const cru = (nome) => fs.readFileSync(path.join(__dirname, '../../tests/fixtures', nome));
const no = (nome) => {
  const n = wf.nodes.find((x) => x.name === nome);
  assert.ok(n, `nó "${nome}" não existe`);
  return n;
};

// --- mini avaliador de expressões do n8n ---------------------------------
function rodarJs(expr, ctx) {
  return new Function('$json', '$env', '$', `return (${expr});`)(ctx.$json, ctx.$env ?? {}, ctx.$);
}

function avaliar(valor, ctx) {
  if (typeof valor !== 'string' || !valor.startsWith('=')) return valor;
  const s = valor.slice(1);
  const unico = s.match(/^\{\{([\s\S]*)\}\}$/);
  if (unico && !unico[1].includes('}}')) return rodarJs(unico[1], ctx);
  return s.replace(/\{\{([\s\S]*?)\}\}/g, (_, e) => String(rodarJs(e, ctx)));
}

function condicaoOk(c, ctx) {
  const a = avaliar(c.leftValue, ctx);
  const b = avaliar(c.rightValue, ctx);
  switch (c.operator.operation) {
    case 'equals': return String(a) === String(b);
    case 'notEmpty': return a !== undefined && a !== null && String(a) !== '';
    case 'gt': return Number(a) > Number(b);
    default: throw new Error(`operador não suportado no teste: ${c.operator.operation}`);
  }
}

function se(nome, ctx) {
  const { conditions, combinator } = no(nome).parameters.conditions;
  const r = conditions.map((c) => condicaoOk(c, ctx));
  return combinator === 'or' ? r.some(Boolean) : r.every(Boolean);
}

function pegar(obj, caminho) {
  return caminho.replace(/\[(\d+)\]/g, '.$1').split('.').reduce((o, k) => o?.[k], obj);
}

// Reproduz o ramo POST até o pedido da API. Devolve [] quando o fluxo para.
function ramoPost(corpoCru, assinatura, env) {
  const webhook = { headers: { 'x-hub-signature-256': assinatura }, body: JSON.parse(corpoCru) };
  const p = no('Calcular assinatura').parameters;
  assert.equal(p.action, 'hmac');
  const segredo = avaliar(p.secret, { $env: env, $json: webhook });
  const item = { ...webhook };
  item[p.dataPropertyName] = segredo
    ? crypto.createHmac('sha256', segredo).update(corpoCru).digest(p.encoding)
    : '';

  if (!se('Assinatura ok?', { $json: item, $env: env })) return [];
  if (!se('É mensagem?', { $json: item, $env: env })) return [];

  const mensagens = pegar(item, no('Separar mensagens').parameters.fieldToSplitOut);
  const $ = (nome) => {
    assert.equal(nome, 'Webhook mensagens (POST)');
    return { first: () => ({ json: webhook }) };
  };
  const campos = no('Montar pedido da API').parameters.assignments.assignments;
  const pedidos = mensagens.map((m) =>
    Object.fromEntries(campos.map((c) => [c.name, avaliar(c.value, { $json: m, $env: env, $ })])),
  );
  const filtro = no('Tem texto?').parameters.conditions.conditions;
  return pedidos.filter((p) => filtro.every((c) => condicaoOk(c, { $json: p, $env: env })));
}

const assinar = (corpo, segredo) =>
  'sha256=' + crypto.createHmac('sha256', segredo).update(corpo).digest('hex');
const ENV = { WHATSAPP_APP_SECRET: 'app-secret', WHATSAPP_VERIFY_TOKEN: 'vt' };

// --- estrutura --------------------------------------------------------------
test('só nós visuais: nenhum nó Code', () => {
  assert.equal(wf.nodes.filter((n) => n.type === 'n8n-nodes-base.code').length, 0);
});

test('conexões apontam para nós existentes', () => {
  const nomes = new Set(wf.nodes.map((n) => n.name));
  for (const [origem, { main }] of Object.entries(wf.connections)) {
    assert.ok(nomes.has(origem), origem);
    for (const saida of main) for (const c of saida) assert.ok(nomes.has(c.node), c.node);
  }
});

test('segredos ficam em Credentials, não no JSON', () => {
  const texto = JSON.stringify(wf);
  assert.doesNotMatch(texto, /EAA[A-Za-z0-9]{20,}/); // formato de token da Meta
  assert.doesNotMatch(texto, /Bearer /);
  for (const nome of ['API /mensagens', 'Enviar resposta', 'Enviar aviso']) {
    assert.equal(no(nome).parameters.genericAuthType, 'httpHeaderAuth');
    assert.equal(no(nome).credentials.httpHeaderAuth.id, '');
  }
});

// --- ramo GET ----------------------------------------------------------------
test('verificação: token certo, errado e não configurado', () => {
  const q = (token) => ({ $json: { query: { 'hub.mode': 'subscribe', 'hub.verify_token': token, 'hub.challenge': '42' } } });
  assert.equal(se('Token ok?', { ...q('vt'), $env: ENV }), true);
  assert.equal(se('Token ok?', { ...q('x'), $env: ENV }), false);
  assert.equal(se('Token ok?', { ...q(''), $env: {} }), false);
  assert.equal(avaliar(no('Devolver challenge').parameters.responseBody, q('vt')), '42');
});

// --- ramo POST ---------------------------------------------------------------
test('mensagem de texto com assinatura certa vira pedido da API', () => {
  const corpo = cru('meta_texto.json');
  assert.deepEqual(ramoPost(corpo, assinar(corpo, 'app-secret'), ENV), [
    {
      telefone: '5511999990000',
      nome: 'Cliente Teste',
      texto: 'Que horas vocês abrem?',
      wa_message_id: 'wamid.TESTE0000000000000000000000000001',
    },
  ]);
});

test('assinatura forjada, ausente ou secret vazio param o fluxo', () => {
  const corpo = cru('meta_texto.json');
  assert.deepEqual(ramoPost(corpo, assinar(corpo, 'outro'), ENV), []);
  assert.deepEqual(ramoPost(corpo, undefined, ENV), []);
  assert.deepEqual(ramoPost(corpo, assinar(corpo, ''), { ...ENV, WHATSAPP_APP_SECRET: '' }), []);
});

test('evento de status para no IF "É mensagem?"', () => {
  const corpo = cru('meta_status.json');
  assert.deepEqual(ramoPost(corpo, assinar(corpo, 'app-secret'), ENV), []);
});

test('botão, áudio e nomes de vários contatos', () => {
  const corpo = cru('meta_misto.json');
  const itens = ramoPost(corpo, assinar(corpo, 'app-secret'), ENV);
  assert.equal(itens.length, 2); // texto só com espaços cai no Filter
  assert.deepEqual(itens[0], { telefone: '5511900000001', nome: 'Ana', texto: 'Ver cardápio', wa_message_id: 'wamid.A1' });
  assert.equal(itens[1].texto, '(cliente enviou audio não suportada)');
  assert.equal(itens[1].nome, 'Bruno');
});

test('API /mensagens recebe os 4 campos', () => {
  const pedido = { telefone: '5511', nome: 'Ana', texto: 'oi', wa_message_id: 'w1' };
  const params = no('API /mensagens').parameters.bodyParameters.parameters;
  const corpo = Object.fromEntries(params.map((p) => [p.name, avaliar(p.value, { $json: pedido })]));
  assert.deepEqual(corpo, pedido);
  assert.equal(avaliar(no('API /mensagens').parameters.url, { $env: { API_URL: 'http://api:8000' } }), 'http://api:8000/mensagens');
});

// --- saída da API --------------------------------------------------------------
test('roteamento por ação', () => {
  const env = { ATENDENTE_TELEFONE: '5511988880000' };
  const casos = {
    responder: [true, false],
    transferir: [true, true],
    aguardar_humano: [false, false],
    ignorar: [false, false],
  };
  for (const [acao, [responde, avisa]] of Object.entries(casos)) {
    const ctx = { $json: { acao }, $env: env };
    assert.equal(se('Tem resposta?', ctx), responde, `${acao} responde`);
    assert.equal(se('Avisar atendente?', ctx), avisa, `${acao} avisa`);
  }
  assert.equal(se('Avisar atendente?', { $json: { acao: 'transferir' }, $env: {} }), false);
});

test('corpo da resposta é JSON válido mesmo com aspas e quebra de linha', () => {
  const texto = 'Abrimos às 18h.\nPeça pelo "app" também.';
  const corpo = JSON.parse(avaliar(no('Enviar resposta').parameters.jsonBody, { $json: { telefone: '5511', texto } }));
  assert.deepEqual(corpo, {
    messaging_product: 'whatsapp', recipient_type: 'individual', to: '5511', type: 'text',
    text: { preview_url: false, body: texto },
  });
  const url = avaliar(no('Enviar resposta').parameters.url, {
    $env: { WHATSAPP_API_VERSION: 'v23.0', WHATSAPP_PHONE_NUMBER_ID: '123' },
  });
  assert.equal(url, 'https://graph.facebook.com/v23.0/123/messages');
});

test('aviso ao atendente leva telefone do cliente e link do painel', () => {
  const corpo = JSON.parse(avaliar(no('Enviar aviso').parameters.jsonBody, {
    $json: { telefone: '5511999990000', conversa_id: 7 },
    $env: { ATENDENTE_TELEFONE: '+55 11 98888-0000', PAINEL_URL: 'http://localhost:8000' },
  }));
  assert.equal(corpo.to, '5511988880000');
  assert.equal(corpo.text.body, 'Cliente 5511999990000 pediu atendimento humano.\nhttp://localhost:8000/painel/conversas/7');
});
