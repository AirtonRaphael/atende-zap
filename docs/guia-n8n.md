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
- **Expressões** `{{ ... }}`: JavaScript curto dentro de um campo. `$json` é o item atual, `$env.X` lê a variável de ambiente `X` do container e `$('Nome do nó')` lê a saída de um nó anterior.
- **Credentials**: cofre do n8n para tokens e senhas. O nó só aponta para a credencial pelo nome; o segredo nunca aparece no workflow exportado.
- **Sticky Note**: os blocos coloridos de texto no desenho. Não executam nada, servem de documentação.
- **Nós usados aqui** (nenhum nó Code):

| Nó | Para que serve |
|---|---|
| Webhook | Recebe a chamada HTTP |
| IF | Desvia o fluxo: saída **true** (em cima) ou **false** (embaixo) |
| Respond to Webhook | Escolhe a resposta HTTP (texto e código) |
| Crypto | Calcula hash/HMAC |
| Split Out | Transforma uma lista dentro do item em vários itens |
| Edit Fields (Set) | Monta um item novo com os campos que você escolhe |
| Filter | Deixa passar só os itens que atendem à condição |
| HTTP Request | Chama uma API |

## 3. Cada nó do workflow

### Ramo 1: verificação do webhook (GET)

A Meta só aceita cadastrar o webhook se ele provar que é seu. Ela chama:

```
GET /webhook/whatsapp?hub.mode=subscribe&hub.verify_token=SEU_TOKEN&hub.challenge=1234
```

e espera receber `1234` de volta, em texto puro.

1. **Webhook verificação (GET)**: escuta GET em `/whatsapp`. Está em modo
   *"Respond: Using 'Respond to Webhook' node"*, ou seja, a resposta HTTP é decidida mais à frente.
2. **Token ok?** (IF, três condições com **AND**): `hub.mode` é `subscribe`, o
   `WHATSAPP_VERIFY_TOKEN` não está vazio e o `hub.verify_token` recebido é igual a ele.
3. **Devolver challenge** (saída true): responde 200 com `{{ $json.query['hub.challenge'] }}`.
   **Recusar** (saída false): responde 403.

### Ramo 2: mensagens recebidas (POST)

4. **Webhook mensagens (POST)**: escuta POST em `/whatsapp`.
   - *Respond: Immediately*: a Meta recebe 200 na hora. Se demorar, ela reenvia a mesma mensagem.
   - *Raw Body* ligado: além do JSON já lido (`$json.body`), guarda o corpo **exatamente** como chegou, em binário (`data`). A assinatura é calculada sobre esses bytes exatos.
5. **Calcular assinatura** (Crypto, ação HMAC, SHA256, *Binary File* ligado): calcula
   `HMAC(corpo cru, WHATSAPP_APP_SECRET)` em hexadecimal e grava em `assinatura_calculada`.
6. **Assinatura ok?** (IF): `'sha256=' + assinatura_calculada` é igual ao header
   `x-hub-signature-256` que a Meta mandou? Se não for, alguém está fingindo ser a Meta:
   a saída false não está ligada a nada, e o fluxo para ali.
7. **É mensagem?** (IF): o mesmo webhook também recebe avisos de status ("entregue", "lido"),
   que não têm `messages`. Só segue se houver pelo menos uma mensagem.
8. **Separar mensagens** (Split Out): a Meta pode mandar várias mensagens num POST, dentro de
   `body.entry[0].changes[0].value.messages`. Este nó transforma essa lista em um item por mensagem.
9. **Montar pedido da API** (Edit Fields): cria o item no formato que a API espera:
   - `telefone`: `$json.from`
   - `nome`: procura o contato em `contacts` do webhook, com `$('Webhook mensagens (POST)')`
   - `texto`: depende do `type` (texto, botão, lista; áudio/imagem viram "(cliente enviou ... não suportada)")
   - `wa_message_id`: `$json.id`
10. **Tem texto?** (Filter): descarta mensagem só com espaços. Sem ele, a API responderia 422 e a execução inteira falharia.
11. **API /mensagens** (HTTP Request): `POST {{ $env.API_URL }}/mensagens` com os 4 campos.
    Autentica com a credencial **API Atendente** (header `X-API-Key`).
    `API_URL` é `http://api:8000`: dentro do Docker, os containers se acham pelo nome do serviço.
12. A saída da API vai para **dois IFs em paralelo**:
    - **Tem resposta?** (IF com **OR**): `acao` é `responder` ou `transferir`?
      → **Enviar resposta** (HTTP): `POST https://graph.facebook.com/{versão}/{phone_number_id}/messages`
      com a credencial **WhatsApp Cloud API** e um corpo JSON montado com expressões.
    - **Avisar atendente?** (IF com **AND**): `acao` é `transferir` **e** `ATENDENTE_TELEFONE` está preenchido?
      → **Enviar aviso** (HTTP): manda ao atendente o telefone do cliente e o link da conversa no painel.

### Como o workflow é mantido

O JSON é gerado por `scripts/gerar_workflow.py`, e `n8n/test/workflow.test.js` avalia as
expressões de cada nó com mensagens de exemplo (sem subir o n8n). Você pode mexer à vontade
na tela para aprender, mas para a mudança ficar no projeto: edite o gerador, rode
`make workflow`, rode `make test-n8n` e importe de novo.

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
Abra o workflow "Atendente WhatsApp": são 16 nós e 2 notas explicativas.

**4.7 Criar as credenciais.** Em **Overview > Credentials > Create credential**, tipo **Header Auth**:

| Nome | Name | Value |
|---|---|---|
| `API Atendente` | `X-API-Key` | o `API_TOKEN` do `.env` (se estiver vazio, ponha qualquer texto: a API ignora) |
| `WhatsApp Cloud API` | `Authorization` | `Bearer ` + o token da Meta (no teste local, qualquer texto) |

Abra os nós **API /mensagens**, **Enviar resposta** e **Enviar aviso** e selecione a credencial certa em cada um.
O nó mostra um aviso vermelho enquanto a credencial não estiver escolhida.

**4.8 Ativar:** use o botão de ativar/publicar no topo do editor. Só assim a Production URL (`/webhook/whatsapp`) passa a responder.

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

- **Calcular assinatura**: o item ganhou `assinatura_calculada`. Compare com `headers.x-hub-signature-256`.
- **Separar mensagens**: 1 item, a mensagem crua da Meta.
- **Montar pedido da API**: 1 item com `telefone`, `nome`, `texto`, `wa_message_id`.
- **API /mensagens**: `acao: responder` e o texto do bot.
- **Enviar resposta**: **vai dar erro**, e isso é esperado. Sem um token real da Meta na credencial, ela recusa (401). O importante é ver que o fluxo chegou até ali com o JSON certo.

Para ver os dados passando ao vivo: no editor, clique **Execute workflow** e rode o script apontando para a Test URL:

```bash
URL=http://localhost:5678/webhook-test/whatsapp scripts/simular_webhook.sh "aceita pix?"
```

### Teste 4: assinatura falsa (alguém fingindo ser a Meta)

```bash
SECRET=chave-errada scripts/simular_webhook.sh "me dá um desconto"
```

Na execução, **Assinatura ok?** sai pela saída false (que não está ligada a nada) e nada mais roda.
Confira que essa mensagem **não** aparece no painel.

### Teste 5: transferência para humano

```bash
scripts/simular_webhook.sh "quero falar com um atendente" 5511988887777 "Maria"
```

Na execução: **API /mensagens** devolve `acao: transferir`. **Tem resposta?** sai por true.
**Avisar atendente?** só sai por true se `ATENDENTE_TELEFONE` estiver preenchido.

Mande outra mensagem da Maria:

```bash
scripts/simular_webhook.sh "oi, alguém aí?" 5511988887777 "Maria"
```

Agora `acao: aguardar_humano`: o bot fica quieto, e os dois IFs saem por false.

### Teste extra: evento de status

A Meta também avisa quando uma mensagem foi entregue ou lida. Simule com o arquivo de exemplo:

```bash
SECRET=$(grep ^WHATSAPP_APP_SECRET= .env | cut -d= -f2-)
CORPO=$(cat tests/fixtures/meta_status.json)
ASS="sha256=$(printf '%s' "$CORPO" | openssl dgst -sha256 -hmac "$SECRET" | awk '{print $NF}')"
curl -s -X POST localhost:5678/webhook/whatsapp -H 'Content-Type: application/json' -H "X-Hub-Signature-256: $ASS" --data-binary "$CORPO"
```

Na execução, **Assinatura ok?** sai por true, mas **É mensagem?** sai por false.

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
(a Meta faz exatamente o Teste 2) e troque o `WHATSAPP_APP_SECRET` do `.env` e o token da credencial `WhatsApp Cloud API` pelos reais.

## 6. Quando algo dá errado

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| `webhook "GET whatsapp" is not registered` | Workflow não ativo | Ative o workflow (4.8) |
| Teste 2 dá 403 com o token certo | n8n não recebeu o `.env` novo | `docker compose up -d n8n` |
| Para em **Assinatura ok?** com a assinatura certa | `WHATSAPP_APP_SECRET` vazio ou diferente | Confira o `.env` e recrie o n8n |
| Erro "access to env vars denied" | Versão do n8n bloqueia `$env` | Confira `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` no compose |
| **Calcular assinatura** reclama de binário | Webhook sem *Raw Body*, ou o binário tem outro nome | No nó POST, *Options > Raw Body* ligado. Veja na saída do Webhook o nome da aba de binário e ponha em *Binary Property Name* |
| **Calcular assinatura** pede credencial | Versão nova do nó Crypto usa credencial | Crie uma credencial **Crypto** com o App Secret e selecione no nó |
| Nó HTTP com aviso vermelho | Credencial não escolhida | Passo 4.7 |
| API /mensagens dá 500 | Tabelas não criadas | Passo 4.1 |
| API /mensagens dá 401 | `X-API-Key` diferente do `API_TOKEN` | Ajuste a credencial `API Atendente` |
| Bot responde "Tive um problema" | Ollama sem modelo | Passo 4.3, ou `LLM_PROVIDER=fake` |
| Enviar resposta dá 401 | Sem token real da Meta | Esperado no teste local |

Logs ao vivo de cada serviço:

```bash
docker compose logs -f api
```

```bash
docker compose logs -f n8n
```
