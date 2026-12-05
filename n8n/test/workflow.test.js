// Executa o código real dos nós Code do workflow gerado, com $input/$env simulados.
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const wf = JSON.parse(
  fs.readFileSync(path.join(__dirname, '../workflows/atendente-whatsapp.json'), 'utf8'),
);
const fixture = (nome) =>
  fs.readFileSync(path.join(__dirname, '../../tests/fixtures', nome));
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;

function rodar(nomeNo, itens, env, helpers = {}) {
  const no = wf.nodes.find((n) => n.name === nomeNo);
  assert.ok(no, `nó ${nomeNo} não existe`);
  const fn = new AsyncFunction('$input', '$env', 'require', no.parameters.jsCode);
  const $input = { all: () => itens, first: () => itens[0] };
  return fn.call({ helpers }, $input, env, require);
}

test('conexões apontam para nós existentes', () => {
  const nomes = new Set(wf.nodes.map((n) => n.name));
  for (const [origem, { main }] of Object.entries(wf.connections)) {
    assert.ok(nomes.has(origem), origem);
    for (const saida of main) for (const c of saida) assert.ok(nomes.has(c.node), c.node);
  }
});

test('nenhum segredo fixo no workflow', () => {
  const texto = JSON.stringify(wf);
  assert.doesNotMatch(texto, /EAA[A-Za-z0-9]{20,}/); // formato de token da Meta
  assert.doesNotMatch(texto, /module\.exports/);
});

test('nó "Checar verify token"', async () => {
  const query = { 'hub.mode': 'subscribe', 'hub.verify_token': 'vt', 'hub.challenge': '42' };
  const ok = await rodar('Checar verify token', [{ json: { query } }], { WHATSAPP_VERIFY_TOKEN: 'vt' });
  assert.deepEqual(ok, [{ json: { ok: true, challenge: '42' } }]);
  const nao = await rodar('Checar verify token', [{ json: { query } }], { WHATSAPP_VERIFY_TOKEN: 'x' });
  assert.equal(nao[0].json.ok, false);
});

test('nó "Validar assinatura e normalizar"', async () => {
  const cru = fixture('meta_texto.json');
  const assinar = (s) => 'sha256=' + crypto.createHmac('sha256', s).update(cru).digest('hex');
  const helpers = { getBinaryDataBuffer: async () => cru };
  const env = { WHATSAPP_APP_SECRET: 'segredo' };

  const ok = await rodar(
    'Validar assinatura e normalizar',
    [{ json: { headers: { 'x-hub-signature-256': assinar('segredo') } } }], env, helpers,
  );
  assert.equal(ok.length, 1);
  assert.equal(ok[0].json.wa_message_id, 'wamid.TESTE0000000000000000000000000001');

  const forjada = await rodar(
    'Validar assinatura e normalizar',
    [{ json: { headers: { 'x-hub-signature-256': assinar('outro') } } }], env, helpers,
  );
  assert.deepEqual(forjada, []);
});

test('nó "Montar resposta"', async () => {
  const r = await rodar('Montar resposta', [{ json: { telefone: '5511', texto: 'Oi', acao: 'responder' } }], {});
  assert.equal(r[0].json.to, '5511');
  assert.equal(r[0].json.text.body, 'Oi');
});

test('nó "Montar aviso ao atendente"', async () => {
  const item = [{ json: { telefone: '5511999990000', conversa_id: 7 } }];
  assert.deepEqual(await rodar('Montar aviso ao atendente', item, {}), []);
  const r = await rodar('Montar aviso ao atendente', item, {
    ATENDENTE_TELEFONE: '+55 11 98888-0000', PAINEL_URL: 'http://localhost:8000',
  });
  assert.equal(r[0].json.to, '5511988880000');
  assert.match(r[0].json.text.body, /5511999990000/);
  assert.match(r[0].json.text.body, /\/painel\/conversas\/7$/);
});
