# Guia do n8n: como o fluxo funciona e como testar à mão

Este guia explica cada peça do workflow e traz um roteiro de testes que você faz
sozinho, do mais simples (curl na API) ao WhatsApp de verdade.

## 1. A ideia geral

```
WhatsApp do cliente
      │
      ▼
Meta (Cloud API) ──POST──► n8n /webhook/whatsapp ──► FastAPI POST /mensagens
                                  │                          │
                                  │◄───── { acao, texto } ───┘
                                  ▼
                   n8n envia a resposta pela Cloud API ──► WhatsApp do cliente
```

Divisão de trabalho:

- **n8n faz I/O**: recebe o webhook, confere se veio mesmo da Meta, traduz o JSON,
  chama a API e envia a resposta. Nada de regra de negócio.
- **FastAPI decide**: busca no FAQ, chama o LLM, decide se transfere para humano,
  grava o histórico. Responde ao n8n com uma **ação**:

| `acao` | O que o n8n faz |
|---|---|
| `responder` | Envia `texto` ao cliente |
| `transferir` | Envia `texto` ao cliente e avisa o atendente |
| `aguardar_humano` | Nada (um humano está cuidando da conversa) |
| `ignorar` | Nada (mensagem repetida: a Meta reenviou o webhook) |

## 2. Conceitos do n8n que você vai ver

- **Workflow**: o desenho com os nós ligados. Cada execução passa **itens** (objetos JSON) de um nó para o próximo.
- **Nó Webhook**: cria uma URL. Quando alguém chama essa URL, o workflow roda.
- **Test URL x Production URL**: todo Webhook tem duas.
  - `/webhook-test/whatsapp`: só funciona depois de clicar em **Execute workflow** no editor, e só para **uma** chamada. Você vê os dados passando nó a nó, ao vivo.
  - `/webhook/whatsapp`: funciona sempre, mas só com o workflow **ativo**. As execuções ficam na aba **Executions**.
- **Expressões** `{{ ... }}`: JavaScript dentro de um campo. `$json` é o item atual. `$env.X` lê a variável de ambiente `X` do container.
- **Nó Code**: JavaScript livre. Recebe todos os itens (`$input.all()`) e devolve uma lista de `{ json: {...} }`. Devolver lista vazia **para** o fluxo naquele ramo.
- **Nó IF**: duas saídas, **true** (em cima) e **false** (embaixo).

## 3. Cada nó do workflow

### Ramo 1: verificação do webhook (GET)

A Meta só aceita cadastrar o webhook se ele provar que é seu. Ela chama:

```
GET /webhook/whatsapp?hub.mode=subscribe&hub.verify_token=SEU_TOKEN&hub.challenge=1234
```

e espera receber `1234` de volta, em texto puro.

1. **Webhook verificação (GET)**: escuta GET em `/whatsapp`. Está em modo
   *"Respond: Using 'Respond to Webhook' node"*, ou seja, a resposta HTTP é decidida mais à frente.
2. **Checar verify token**: compara `hub.verify_token` com `WHATSAPP_VERIFY_TOKEN` do `.env`.
   Sai `{ ok: true, challenge: "1234" }` ou `{ ok: false }`.
3. **Token ok?** (IF): `$json.ok` verdadeiro?
4. **Devolver challenge**: responde 200 com o challenge. **Recusar**: responde 403.

### Ramo 2: mensagens recebidas (POST)

5. **Webhook mensagens (POST)**: escuta POST em `/whatsapp`.
   - *Respond: Immediately*: a Meta recebe 200 na hora. Se demorar, ela reenvia a mesma mensagem.
   - *Raw Body* ligado: guarda o corpo **exatamente** como chegou (em binário), necessário para conferir a assinatura.
6. **Validar assinatura e normalizar** (Code):
   - A Meta assina cada POST: `X-Hub-Signature-256 = sha256=HMAC(corpo, App Secret)`.
     O nó recalcula com `WHATSAPP_APP_SECRET`. Se não bater, alguém está fingindo ser a Meta: o nó devolve lista vazia e o fluxo para.
   - Traduz o JSON da Meta (aninhado em `entry[].changes[].value.messages[]`) para o formato simples da API:
     `{ telefone, nome, texto, wa_message_id }`.
   - Ignora eventos de status ("entregue", "lido"), que também chegam nesse webhook.
7. **API /mensagens** (HTTP Request): `POST {{API_URL}}/mensagens` com o item, e o header `X-API-Key: {{API_TOKEN}}`.
   `API_URL` é `http://api:8000`: dentro do Docker, os containers se acham pelo nome do serviço.
8. A saída da API vai para **dois IFs em paralelo**:
   - **Tem resposta?**: `acao` é `responder` ou `transferir`?
     - **Montar resposta** (Code): monta o JSON que a Cloud API exige (`messaging_product`, `to`, `type: text`...).
     - **Enviar resposta** (HTTP): `POST https://graph.facebook.com/{versão}/{phone_number_id}/messages` com `Authorization: Bearer {WHATSAPP_TOKEN}`.
   - **Transferiu?**: `acao` é `transferir`?
     - **Montar aviso ao atendente** (Code): se `ATENDENTE_TELEFONE` estiver vazio, devolve lista vazia e não avisa ninguém. Senão, monta a mensagem com o link do painel.
     - **Enviar aviso** (HTTP): mesma chamada da Cloud API, para o atendente.

### Por que o código dos nós Code está em outro arquivo?

Código colado no n8n não tem teste. Aqui a lógica fica em `n8n/src/whatsapp.js`
(testada com `node --test`) e `scripts/gerar_workflow.py` embute esse código nos nós.
**Se mudar algo no n8n pela tela, a mudança se perde na próxima geração.** Para mudar
de verdade: edite o JS, rode `make workflow` e importe de novo.

## 4. Preparar o ambiente (uma vez)

Rode na pasta do projeto. Cada passo diz o que ele faz.

**4.1 Criar as tabelas** (aplica as migrations do Alembic no Postgres):

```bash
docker compose exec api alembic upgrade head
```

**4.2 Popular o FAQ da pizzaria de exemplo:**

```bash
docker compose exec api python -m app.seed
```

Confira: `curl localhost:8000/faq` deve listar 7 perguntas.

**4.3 Baixar o modelo do Ollama** (uns 2 GB, demora na primeira vez):

```bash
docker compose exec ollama ollama pull qwen2.5:3b
```

Sem isso, o LLM falha e o bot responde "Tive um problema para responder agora".
Se a máquina sofrer, troque no `.env` para `LLM_PROVIDER=fake` (resposta fixa, só para testar o fluxo).

**4.4 Conferir o `.env`.** Para os testes locais, preencha:

- `WHATSAPP_VERIFY_TOKEN`: qualquer texto, ex. `meu-token-local`.
- `WHATSAPP_APP_SECRET`: qualquer texto por enquanto, ex. `segredo-local`. **Vazio, o n8n descarta todas as mensagens.** Quando ligar na Meta de verdade, troque pelo App Secret real.
- `PAINEL_SENHA`: a senha do painel.

Depois de mudar o `.env`, recrie os containers que leem essas variáveis:

```bash
docker compose up -d api n8n
```

**4.5 Criar sua conta no n8n:** abra http://localhost:5678, cadastre o usuário dono (fica só no seu container).

**4.6 Importar o workflow.** Pela linha de comando:

```bash
make n8n-import
```

ou pela tela: **Workflows > ⋯ > Import from file** e escolha `n8n/workflows/atendente-whatsapp.json`.
Abra o workflow "Atendente WhatsApp" e confira se aparecem os 14 nós.

**4.7 Ativar:** use o botão de ativar/publicar no topo do editor. Só assim a Production URL (`/webhook/whatsapp`) passa a responder.

## 5. Roteiro de testes manuais

Faça na ordem. Cada teste isola uma camada; se algo falhar, você sabe onde olhar.

### Teste 1: API sozinha, sem n8n

```bash
curl -s -X POST localhost:8000/mensagens \
  -H 'Content-Type: application/json' \
  -d '{"telefone":"5511999990000","texto":"que horas abre?","wa_message_id":"teste-1"}'
```

Esperado: `"acao":"responder"` e um texto falando do horário.
Rode **o mesmo comando de novo**: agora vem `"acao":"ignorar"` (idempotência: mesmo `wa_message_id`).

Se `API_TOKEN` estiver preenchido no `.env`, acrescente `-H "X-API-Key: SEU_TOKEN"`; sem ele vem 401.

### Teste 2: verificação do webhook (o que a Meta faz no cadastro)

```bash
curl -s "localhost:5678/webhook/whatsapp?hub.mode=subscribe&hub.verify_token=meu-token-local&hub.challenge=4242"
```

Esperado: `4242`. Agora com token errado:

```bash
curl -s -o /dev/null -w '%{http_code}\n' "localhost:5678/webhook/whatsapp?hub.mode=subscribe&hub.verify_token=errado&hub.challenge=4242"
```

Esperado: `403`. No n8n, aba **Executions**, você vê as duas execuções e por qual saída do IF cada uma passou.

### Teste 3: mensagem simulada da Meta, com assinatura

O script monta o mesmo JSON da Meta, assina com o seu `WHATSAPP_APP_SECRET` e faz o POST:

```bash
scripts/simular_webhook.sh "que horas vocês abrem?"
```

A resposta do curl é só `{"message":"Workflow was started"}`: o n8n respondeu na hora, como a Meta exige.
Agora abra **Executions** e clique na execução mais recente. Clique em cada nó e veja a entrada e a saída:

- **Validar assinatura e normalizar**: 1 item com `telefone`, `texto`, `wa_message_id`.
- **API /mensagens**: `acao: responder` e o texto do bot.
- **Enviar resposta**: **vai dar erro**, e isso é esperado. Sem um `WHATSAPP_TOKEN` real, a Meta recusa (401). O importante é ver que o fluxo chegou até ali com o JSON certo.

Para ver os dados passando ao vivo: no editor, clique **Execute workflow** e rode o script apontando para a Test URL:

```bash
URL=http://localhost:5678/webhook-test/whatsapp scripts/simular_webhook.sh "aceita pix?"
```

### Teste 4: assinatura falsa (alguém fingindo ser a Meta)

```bash
SECRET=chave-errada scripts/simular_webhook.sh "me dá um desconto"
```

Na execução, **Validar assinatura e normalizar** sai com 0 itens e nada mais roda.
Confira que essa mensagem **não** aparece no painel.

### Teste 5: transferência para humano

```bash
scripts/simular_webhook.sh "quero falar com um atendente" 5511988887777 "Maria"
```

Na execução: **API /mensagens** devolve `acao: transferir`, e os dois IFs saem por true.
**Montar aviso ao atendente** sai vazio se `ATENDENTE_TELEFONE` estiver vazio.

Mande outra mensagem da Maria:

```bash
scripts/simular_webhook.sh "oi, alguém aí?" 5511988887777 "Maria"
```

Agora `acao: aguardar_humano`: o bot fica quieto, e os dois IFs saem por false.

### Teste 6: falhas seguidas também transferem

```bash
scripts/simular_webhook.sh "qual a capital da França?" 5511977776666 "João"
```

```bash
scripts/simular_webhook.sh "e da Itália?" 5511977776666 "João"
```

A primeira responde "Não encontrei essa informação", a segunda transfere.

### Teste 7: painel

Abra http://localhost:8000/painel (usuário `admin`, senha do `PAINEL_SENHA`).

- O filtro **Com humano** mostra Maria e João.
- Abra a Maria, veja o histórico e clique **Devolver para o bot**.
- Mande de novo pela Maria (`scripts/simular_webhook.sh "que horas abre?" 5511988887777 "Maria"`): o bot volta a responder.

### Teste 8: WhatsApp de verdade

Precisa do app na Meta e do túnel HTTPS. O passo a passo está em [`n8n/README.md`](../n8n/README.md).
Resumo: `make tunel`, ponha a URL em `N8N_WEBHOOK_URL`, `docker compose up -d n8n`, cadastre
`https://xxxx.trycloudflare.com/webhook/whatsapp` na Meta com o seu verify token
(a Meta faz exatamente o Teste 2) e troque `WHATSAPP_APP_SECRET` e `WHATSAPP_TOKEN` pelos reais.

## 6. Quando algo dá errado

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| `webhook "GET whatsapp" is not registered` | Workflow não ativo | Ative o workflow (4.7) |
| Teste 2 dá 403 com o token certo | n8n não recebeu o `.env` novo | `docker compose up -d n8n` |
| Execução para em "Validar assinatura" com 0 itens | `WHATSAPP_APP_SECRET` vazio ou diferente | Confira o `.env` e recrie o n8n |
| Erro "access to env vars denied" | Versão do n8n bloqueia `$env` | Confira `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` no compose |
| Erro em `require('crypto')` | Módulo não liberado | Confira `NODE_FUNCTION_ALLOW_BUILTIN=crypto` |
| Erro em `getBinaryDataBuffer` | Webhook sem *Raw Body* | No nó POST, *Options > Raw Body* ligado |
| API /mensagens dá 500 | Tabelas não criadas | Passo 4.1 |
| API /mensagens dá 401 | `API_TOKEN` diferente entre API e n8n | Mesmo valor no `.env`, recrie `api` e `n8n` |
| Bot responde "Tive um problema" | Ollama sem modelo | Passo 4.3, ou `LLM_PROVIDER=fake` |
| Enviar resposta dá 401 | Sem `WHATSAPP_TOKEN` real | Esperado no teste local |

Logs ao vivo de cada serviço:

```bash
docker compose logs -f api
```

```bash
docker compose logs -f n8n
```
