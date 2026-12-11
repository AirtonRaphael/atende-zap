// Testa o workflow gerado sem subir o n8n: avalia as expressões {{ }} de cada nó
// com dados simulados e reproduz o caminho de um item pelos nós.
const test = require('node:test');
const assert = require('node:assert/strict');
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
    case 'notEmpty':
      if (Array.isArray(a)) return a.length > 0;
      return a !== undefined && a !== null && String(a) !== '';
    case 'true': return a === true;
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

// Reproduz o ramo POST até o pedido da API, a partir da saída (simulada) do nó
// "API validar assinatura". Devolve [] quando o fluxo para.
function ramoPost(saidaValidar) {
  const item = saidaValidar;
  if (!se('Assinatura ok?', { $json: item })) return [];
  if (!se('É mensagem?', { $json: item })) return [];

  const mensagens = pegar(item, no('Separar mensagens').parameters.fieldToSplitOut);
  const $ = (nome) => {
    assert.equal(nome, 'API validar assinatura');
    return { first: () => ({ json: saidaValidar }) };
  };
  const campos = no('Montar pedido da API').parameters.assignments.assignments;
  const pedidos = mensagens.map((m) =>
    Object.fromEntries(campos.map((c) => [c.name, avaliar(c.value, { $json: m, $ })])),
  );
  const filtro = no('Tem texto?').parameters.conditions.conditions;
  return pedidos.filter((p) => filtro.every((c) => condicaoOk(c, { $json: p })));
}

const validada = (nome, extra = {}) => ({
  valida: true,
  body: JSON.parse(cru(nome)),
  atendente_telefone: '5511988880000',
  painel_url: 'http://localhost:8000',
  ...extra,
});

// --- estrutura --------------------------------------------------------------
test('ID fixo: reimportar atualiza o mesmo workflow em vez de criar cópia', () => {
  assert.equal(wf.id, 'oVWptNuHaEkQsurj');
});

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

test('segredos: só a credencial API Atendente e só $env.API_URL', () => {
  const texto = JSON.stringify(wf);
  assert.doesNotMatch(texto, /EAA[A-Za-z0-9]{20,}/); // formato de token da Meta
  assert.doesNotMatch(texto, /Bearer /);
  assert.equal(wf.nodes.filter((n) => n.type === 'n8n-nodes-base.crypto').length, 0);
  assert.doesNotMatch(texto, /WhatsApp Cloud API/);
  for (const n of wf.nodes) {
    for (const cred of Object.values(n.credentials ?? {})) {
      assert.equal(cred.name, 'API Atendente', n.name);
      assert.equal(cred.id, '');
    }
  }
  const usos = texto.match(/\$env\.[A-Za-z_]+/g) ?? [];
  assert.ok(usos.length > 0);
  for (const u of usos) assert.equal(u, '$env.API_URL');
  const http = wf.nodes.filter((n) => n.type === 'n8n-nodes-base.httpRequest');
  assert.equal(http.length, 5);
  for (const n of http) assert.equal(n.parameters.genericAuthType, 'httpHeaderAuth', n.name);
});

// --- ramo GET ----------------------------------------------------------------
test('verificação: manda modo e token para a API e segue pelo valido', () => {
  const q = { 'hub.mode': 'subscribe', 'hub.verify_token': 'vt', 'hub.challenge': '42' };
  const req = no('API verificar token').parameters;
  assert.equal(avaliar(req.url, { $env: { API_URL: 'http://api:8000' } }),
    'http://api:8000/whatsapp/webhook/default/verificar');
  const corpo = Object.fromEntries(req.bodyParameters.parameters
    .map((p) => [p.name, avaliar(p.value, { $json: { query: q } })]));
  assert.deepEqual(corpo, { modo: 'subscribe', token: 'vt' });

  assert.equal(se('Token ok?', { $json: { valido: true } }), true);
  assert.equal(se('Token ok?', { $json: { valido: false } }), false);
  const $ = (nome) => {
    assert.equal(nome, 'Webhook verificação (GET)');
    return { item: { json: { query: q } } };
  };
  assert.equal(avaliar(no('Devolver challenge').parameters.responseBody, { $json: { valido: true }, $ }), '42');
  assert.equal(no('Devolver challenge').parameters.options.responseCode, 200);
  assert.equal(no('Recusar').parameters.options.responseCode, 403);
  const lig = wf.connections['Token ok?'].main;
  assert.equal(lig[0][0].node, 'Devolver challenge');
  assert.equal(lig[1][0].node, 'Recusar');
});

// --- ramo POST ---------------------------------------------------------------
test('validar manda o corpo cru e o header de assinatura', () => {
  const p = no('API validar assinatura').parameters;
  assert.equal(p.method, 'POST');
  assert.equal(p.sendBody, true);
  assert.equal(p.contentType, 'binaryData');
  assert.equal(p.inputDataFieldName, 'data');
  assert.equal(avaliar(p.url, { $env: { API_URL: 'http://api:8000' } }),
    'http://api:8000/whatsapp/webhook/default/validar');
  assert.equal(p.sendHeaders, true);
  const [h] = p.headerParameters.parameters;
  assert.equal(h.name, 'X-Hub-Signature-256');
  assert.equal(avaliar(h.value, { $json: { headers: { 'x-hub-signature-256': 'sha256=abc' } } }), 'sha256=abc');
  assert.equal(no('Webhook mensagens (POST)').parameters.options.rawBody, true);
  assert.equal(wf.connections['Webhook mensagens (POST)'].main[0][0].node, 'API validar assinatura');
});

test('mensagem de texto validada vira pedido da API', () => {
  assert.deepEqual(ramoPost(validada('meta_texto.json')), [
    {
      telefone: '5511999990000',
      nome: 'Cliente Teste',
      texto: 'Que horas vocês abrem?',
      wa_message_id: 'wamid.TESTE0000000000000000000000000001',
    },
  ]);
});

test('assinatura inválida para no IF "Assinatura ok?"', () => {
  assert.deepEqual(ramoPost({ valida: false, body: null, atendente_telefone: '', painel_url: '' }), []);
});

test('evento de status para no IF "É mensagem?"', () => {
  assert.deepEqual(ramoPost(validada('meta_status.json')), []);
});

test('corpo nulo ou sem entry para no IF "É mensagem?" sem lançar erro', () => {
  const base = { valida: true, atendente_telefone: '', painel_url: '' };
  assert.deepEqual(ramoPost({ ...base, body: null }), []);
  assert.deepEqual(ramoPost({ ...base, body: {} }), []);
  assert.deepEqual(ramoPost({ ...base, body: { entry: [] } }), []);
});

test('botão, áudio e nomes de vários contatos', () => {
  const itens = ramoPost(validada('meta_misto.json'));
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
  assert.equal(avaliar(no('API /mensagens').parameters.url, { $env: { API_URL: 'http://api:8000' } }), 'http://api:8000/mensagens/default');
});

test('API /mensagens espera até 60 s (o agente pode levar várias rodadas); as outras 30 s', () => {
  assert.equal(no('API /mensagens').parameters.options.timeout, 60000);
  for (const n of wf.nodes.filter((x) => x.type === 'n8n-nodes-base.httpRequest' && x.name !== 'API /mensagens')) {
    assert.equal(n.parameters.options.timeout, 30000, n.name);
  }
});

// --- saída da API --------------------------------------------------------------
const saidaValidar = (tel) => ({ atendente_telefone: tel, painel_url: 'http://localhost:8000' });
const $validar = (tel) => (nome) => {
  assert.equal(nome, 'API validar assinatura');
  return { first: () => ({ json: saidaValidar(tel) }) };
};

test('roteamento por ação', () => {
  const casos = {
    responder: [true, false],
    transferir: [true, true],
    aguardar_humano: [false, false],
    ignorar: [false, false],
  };
  for (const [acao, [responde, avisa]] of Object.entries(casos)) {
    const ctx = { $json: { acao }, $: $validar('5511988880000') };
    assert.equal(se('Tem resposta?', ctx), responde, `${acao} responde`);
    assert.equal(se('Avisar atendente?', ctx), avisa, `${acao} avisa`);
  }
  // sem atendente configurado, não avisa
  assert.equal(se('Avisar atendente?', { $json: { acao: 'transferir' }, $: $validar('') }), false);
});

test('API enviar resposta manda telefone e texto, mesmo com aspas e quebra de linha', () => {
  const texto = 'Abrimos às 18h.\nPeça pelo "app" também.';
  const p = no('API enviar resposta').parameters;
  assert.equal(avaliar(p.url, { $env: { API_URL: 'http://api:8000' } }), 'http://api:8000/whatsapp/default/enviar');
  const corpo = JSON.parse(avaliar(p.jsonBody, { $json: { telefone: '5511999990000', texto } }));
  assert.deepEqual(corpo, { telefone: '5511999990000', texto });
});

test('aviso ao atendente usa atendente_telefone e painel_url da validação', () => {
  const p = no('API avisar atendente').parameters;
  assert.equal(avaliar(p.url, { $env: { API_URL: 'http://api:8000' } }), 'http://api:8000/whatsapp/default/enviar');
  const corpo = JSON.parse(avaliar(p.jsonBody, {
    $json: { telefone: '5511999990000', conversa_id: 7 },
    $: $validar('+55 11 98888-0000'),
  }));
  assert.deepEqual(corpo, {
    telefone: '5511988880000',
    texto: 'Cliente 5511999990000 pediu atendimento humano.\nhttp://localhost:8000/painel/conversas/7',
  });
});
