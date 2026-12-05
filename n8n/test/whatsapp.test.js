const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const w = require('../src/whatsapp.js');

const fixture = (nome) =>
  JSON.parse(fs.readFileSync(path.join(__dirname, '../../tests/fixtures', nome), 'utf8'));

test('desafio: token certo devolve challenge', () => {
  const q = { 'hub.mode': 'subscribe', 'hub.verify_token': 'segredo', 'hub.challenge': '1158201444' };
  assert.deepEqual(w.verificarDesafio(q, 'segredo'), { ok: true, challenge: '1158201444' });
});

test('desafio: token errado, modo errado ou token vazio falham', () => {
  const q = { 'hub.mode': 'subscribe', 'hub.verify_token': 'x', 'hub.challenge': '1' };
  assert.equal(w.verificarDesafio(q, 'segredo').ok, false);
  assert.equal(w.verificarDesafio({ ...q, 'hub.mode': 'outro', 'hub.verify_token': 'segredo' }, 'segredo').ok, false);
  assert.equal(w.verificarDesafio({ ...q, 'hub.verify_token': '' }, '').ok, false);
  assert.equal(w.verificarDesafio(undefined, 'segredo').ok, false);
});

test('assinatura: HMAC certo passa, adulterado falha', () => {
  const corpo = Buffer.from(JSON.stringify(fixture('meta_texto.json')));
  const sig = 'sha256=' + crypto.createHmac('sha256', 'app-secret').update(corpo).digest('hex');
  assert.equal(w.assinaturaValida(corpo, sig, 'app-secret'), true);
  assert.equal(w.assinaturaValida(Buffer.concat([corpo, Buffer.from(' ')]), sig, 'app-secret'), false);
  assert.equal(w.assinaturaValida(corpo, sig, 'outro-secret'), false);
  assert.equal(w.assinaturaValida(corpo, 'sha256=abc', 'app-secret'), false);
  assert.equal(w.assinaturaValida(corpo, undefined, 'app-secret'), false);
  assert.equal(w.assinaturaValida(corpo, sig, ''), false);
});

test('normalizar: mensagem de texto', () => {
  assert.deepEqual(w.normalizar(fixture('meta_texto.json')), [
    {
      telefone: '5511999990000',
      nome: 'Cliente Teste',
      texto: 'Que horas vocês abrem?',
      wa_message_id: 'wamid.TESTE0000000000000000000000000001',
    },
  ]);
});

test('normalizar: evento de status é ignorado', () => {
  assert.deepEqual(w.normalizar(fixture('meta_status.json')), []);
});

test('normalizar: botão, áudio e texto vazio', () => {
  const itens = w.normalizar(fixture('meta_misto.json'));
  assert.equal(itens.length, 2);
  assert.deepEqual(itens[0], { telefone: '5511900000001', nome: 'Ana', texto: 'Ver cardápio', wa_message_id: 'wamid.A1' });
  assert.equal(itens[1].texto, '(cliente enviou audio não suportada)');
  assert.equal(itens[1].nome, 'Bruno');
});

test('normalizar: payload estranho não quebra', () => {
  assert.deepEqual(w.normalizar(null), []);
  assert.deepEqual(w.normalizar({ object: 'page' }), []);
  assert.deepEqual(w.normalizar({ object: 'whatsapp_business_account', entry: [{ changes: [{ field: 'outro' }] }] }), []);
});

test('normalizar: texto longo é cortado em 4096', () => {
  const corpo = fixture('meta_texto.json');
  corpo.entry[0].changes[0].value.messages[0].text.body = 'a'.repeat(5000);
  assert.equal(w.normalizar(corpo)[0].texto.length, 4096);
});

test('mensagemTexto: formato da Cloud API', () => {
  assert.deepEqual(w.mensagemTexto('5511999990000', 'Oi'), {
    messaging_product: 'whatsapp',
    recipient_type: 'individual',
    to: '5511999990000',
    type: 'text',
    text: { preview_url: false, body: 'Oi' },
  });
});
