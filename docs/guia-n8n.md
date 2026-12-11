# Guia do n8n: como o fluxo funciona e como testar à mão

Este guia explica cada peça do workflow e traz um roteiro de testes que você faz
sozinho, do mais simples (curl na API) ao WhatsApp de verdade.

**Multi-tenant:** cada tenant tem seu próprio app da Meta e seu próprio workflow n8n,
identificado pelo `slug` do tenant (cadastrado no painel `/admin`). Os exemplos abaixo usam
o slug `padaria-joao`; troque pelo slug do seu tenant (ou gere/importe sem `SLUG` pro tenant
`default`, usado nos testes). Veja [n8n/README.md](../n8n/README.md#multi-tenant-um-workflow-por-tenant).

## 1. A ideia geral

```
WhatsApp do cliente
      │
      ▼
Meta (Cloud API) ──POST──► n8n /webhook/whatsapp ──► FastAPI /whatsapp/webhook/padaria-joao/validar
                                  │                   FastAPI /mensagens/padaria-joao
                                  │◄───── { acao, texto } ───┘
                                  ▼
             n8n manda o texto para FastAPI /whatsapp/padaria-joao/enviar ──► Cloud API ──► WhatsApp do cliente
```

Divisão de trabalho:

- **n8n faz I/O e orquestra**: recebe o webhook, traduz o JSON, chama a API e
  repassa a resposta. **Não guarda nenhum segredo da Meta**: validar a assinatura,
  conferir o token de verificação e enviar mensagem são rotas da API, que lê a
  configuração de Painel > Configurações (segredos cifrados no banco).
- **FastAPI decide**: consulta a base de conhecimento, chama o LLM, decide se transfere para humano,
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
- **Expressões** `{{ ... }}`: JavaScript curto dentro de um campo. `$json` é o item atual, `$env.X` lê a variável de ambiente `X` do container (aqui só `API_URL`) e `$('Nome do nó')` lê a saída de um nó anterior.
- **Credentials**: cofre do n8n para tokens e senhas. O nó só aponta para a credencial pelo nome; o segredo nunca aparece no workflow exportado. Este workflow usa **uma só**: `API Atendente`.
- **Sticky Note**: os blocos coloridos de texto no desenho. Não executam nada, servem de documentação.
- **Nós usados aqui** (nenhum nó Code):

| Nó | Para que serve |
|---|---|
| Webhook | Recebe a chamada HTTP |
| IF | Desvia o fluxo: saída **true** (em cima) ou **false** (embaixo) |
| Respond to Webhook | Escolhe a resposta HTTP (texto e código) |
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

e espera receber `1234` de volta, em texto puro. O n8n não sabe qual é o seu token: quem sabe é a API.

1. **Webhook verificação (GET)**: escuta GET em `/whatsapp`. Está em modo
   *"Respond: Using 'Respond to Webhook' node"*, ou seja, a resposta HTTP é decidida mais à frente.
2. **API verificar token** (HTTP Request): `POST {{ $env.API_URL }}/whatsapp/webhook/padaria-joao/verificar`
   com `{modo, token}` tirados da query. A API compara com o verify token salvo em
   Painel > Configurações e responde `{"valido": true}` ou `false`.
3. **Token ok?** (IF): `valido` é `true`?
4. **Devolver challenge** (saída true): responde 200 com o `hub.challenge`, lido do nó do webhook
   com `$('Webhook verificação (GET)').item.json.query['hub.challenge']` (o item atual já é a resposta da API).
   **Recusar** (saída false): responde 403.

### Ramo 2: mensagens recebidas (POST)

5. **Webhook mensagens (POST)**: escuta POST em `/whatsapp`.
   - *Respond: Immediately*: a Meta recebe 200 na hora. Se demorar, ela reenvia a mesma mensagem.
   - *Raw Body* ligado: além do JSON já lido (`$json.body`), guarda o corpo **exatamente** como chegou, em binário (`data`). A assinatura é calculada sobre esses bytes exatos.
6. **API validar assinatura** (HTTP Request): `POST /whatsapp/webhook/padaria-joao/validar`, enviando o corpo cru
   (*Body Content Type: n8n Binary File*, campo `data`) e o header
   `X-Hub-Signature-256` copiado do webhook. A API recalcula o HMAC com o App Secret e responde:
   `valida` (true/false), `body` (o JSON da Meta já lido), `atendente_telefone` e `painel_url`.
   Os dois últimos são usados mais adiante, por isso este nó é lido de novo com `$('API validar assinatura')`.
7. **Assinatura ok?** (IF): `valida` é `true`? Se não for, alguém está fingindo ser a Meta:
   a saída false não está ligada a nada, e o fluxo para ali.
8. **É mensagem?** (IF): o mesmo webhook também recebe avisos de status ("entregue", "lido"),
   que não têm `messages`. Só segue se `body.entry[0].changes[0].value.messages` não estiver vazio.
9. **Separar mensagens** (Split Out): a Meta pode mandar várias mensagens num POST, dentro de
   `body.entry[0].changes[0].value.messages`. Este nó transforma essa lista em um item por mensagem.
10. **Montar pedido da API** (Edit Fields): cria o item no formato que a API espera:
    - `telefone`: `$json.from`
    - `nome`: procura o contato em `contacts` na saída de `$('API validar assinatura')`
    - `texto`: depende do `type` (texto, botão, lista; áudio/imagem viram "(cliente enviou ... não suportada)")
    - `wa_message_id`: `$json.id`
11. **Tem texto?** (Filter): descarta mensagem só com espaços. Sem ele, a API responderia 422 e a execução inteira falharia.
12. **API /mensagens** (HTTP Request): `POST {{ $env.API_URL }}/mensagens/padaria-joao` com os 4 campos.
    `API_URL` é `http://api:8000`: dentro do Docker, os containers se acham pelo nome do serviço.
13. A saída da API vai para **dois IFs em paralelo**:
    - **Tem resposta?** (IF com **OR**): `acao` é `responder` ou `transferir`?
      → **API enviar resposta** (HTTP): `POST /whatsapp/padaria-joao/enviar` com `{telefone, texto}`.
      A API fala com a Cloud API usando o token salvo no painel.
    - **Avisar atendente?** (IF com **AND**): `acao` é `transferir` **e** o `atendente_telefone`
      (vindo de **API validar assinatura**) está preenchido?
      → **API avisar atendente** (HTTP): `POST /whatsapp/padaria-joao/enviar` para o telefone do atendente, com o
      telefone do cliente e o link `painel_url/painel/conversas/{conversa_id}`.

### A credencial única

Os 5 nós HTTP (**API verificar token**, **API validar assinatura**, **API /mensagens**,
**API enviar resposta**, **API avisar atendente**) usam a mesma credencial **API Atendente**
(Header Auth, `X-API-Key`). Nenhum token da Meta nem App Secret existe no n8n, nem em credencial, nem em variável, nem nos
dados das execuções. O verify token também não é guardado nem comparado no n8n; só passa por ele
na URL do GET de verificação da Meta (`hub.verify_token`), então aparece nos dados dessa execução.

### Como o workflow é mantido

O JSON é gerado por `scripts/gerar_workflow.py`, e `n8n/test/workflow.test.js` avalia as
expressões de cada nó com mensagens de exemplo (sem subir o n8n). Você pode mexer à vontade
na tela para aprender, mas para a mudança ficar no projeto: edite o gerador, rode
`make workflow SLUG=<slug>`, rode `make test-n8n` e importe de novo (`make n8n-import SLUG=<slug>`).

## 4. Preparar o ambiente (uma vez)

Rode na pasta do projeto. Cada passo diz o que ele faz.

**4.1 Criar as tabelas** (aplica as migrations do Alembic no Postgres):

```bash
docker compose exec api alembic upgrade head
```

**4.2 Preparar a configuração do negócio:**

```bash
docker compose exec api python -m app.seed
```

Isso só garante a linha de configuração. A base de conhecimento é preenchida em Painel >
Configurações > Informações: escreva o texto, **Organizar**, confira o rascunho e **Publicar**.
Até publicar, o bot transfere as perguntas sobre o negócio para uma pessoa.

**4.3 Configurar a IA**: a IA é a sua conta no provedor. Em Painel > Configurações > IA,
escolha o provedor, informe o modelo e cole a chave de API; salve e clique em **Testar IA**.
Sem isso, o bot responde "Tive um problema para responder agora".

**4.4 Conferir o `.env`** (só infraestrutura). Preencha:

- `API_TOKEN`: a chave que o n8n manda para a API (`openssl rand -hex 32`).
- `CONFIG_CHAVE`: chave que cifra os segredos salvos no banco. Gere com
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` e guarde: sem ela os segredos não abrem.
- `JWT_CHAVE`: segredo que assina os tokens de login do painel/admin (`openssl rand -hex 32`).
  `PAINEL_URL` e `N8N_WEBHOOK_URL` já vêm com o valor local.

Token da Meta, Phone number ID, App Secret, verify token e telefone do atendente **não** vão
mais no `.env`: ficam em Painel > Configurações (passo 4.9). Depois de mudar o `.env`, recrie os containers:

```bash
docker compose up -d api n8n
```

**4.5 Criar sua conta no n8n:** abra http://localhost:5678, cadastre o usuário dono (fica só no seu container).

**4.6 Importar o workflow.** Pela linha de comando:

```bash
make n8n-import SLUG=padaria-joao   # ou sem SLUG pro tenant default
```

ou pela tela: **Workflows > ⋯ > Import from file** e escolha `n8n/workflows/atendente-whatsapp.json`.
Abra o workflow "Atendente WhatsApp": são 17 nós e 2 notas explicativas.

O arquivo tem um ID fixo por tenant: rodar `make n8n-import SLUG=<slug>` de novo **atualiza** o mesmo workflow (não cria
cópia). O import sempre deixa o workflow desativado; depois de importar, clique em **Publish** outra vez.

**4.7 Criar a credencial.** Em **Overview > Credentials > Create credential**, tipo **Header Auth**:

| Nome | Name | Value |
|---|---|---|
| `API Atendente` | `X-API-Key` | o `API_TOKEN` do `.env` |

Abra os cinco nós HTTP (**API verificar token**, **API validar assinatura**, **API /mensagens**,
**API enviar resposta**, **API avisar atendente**) e selecione `API Atendente` em cada um.
O nó mostra um aviso vermelho enquanto a credencial não estiver escolhida.

**4.8 Ativar:** use o botão de ativar/publicar no topo do editor. Só assim a Production URL (`/webhook/whatsapp`) passa a responder.

**4.9 Criar o login e salvar a configuração do WhatsApp no painel.** O painel usa login por
e-mail/senha (JWT), não mais usuário fixo do `.env`. Crie o primeiro admin da plataforma:

```bash
make criar-admin
```

Faça login em http://localhost:8000/login com esse e-mail/senha: você cai no painel `/admin`.
Crie um tenant (negócio) e o usuário assinante dele em **Tenants > Criar**. Saia e entre de novo
com o login do assinante — agora você cai em http://localhost:8000/painel/configuracoes, que é
onde fica a configuração do WhatsApp daquele negócio.

Para os **testes locais** (Testes 1 a 7), preencha valores de mentira e clique **Salvar**:

- **Segredo do app (App Secret):** `segredo-local`. É com ele que a API confere a assinatura; o script de simulação usa o mesmo valor.
- **Telefone do atendente:** `5511988880000` (só para o aviso de transferência aparecer no Teste 5).
- Phone number ID e WABA: só números (ex.: `123456789`), ou deixe vazio. Token: qualquer texto, ou deixe vazio. Sem valores reais da Meta, só o envio falha (502), o resto do fluxo funciona.

O **verify token** você não digita: o painel gera um e mostra no bloco **Cole isto na Meta**
(campo "Verify token", com botão Copiar). Anote esse valor: é ele que o Teste 2 usa.

**Testar conexão** e **Ativar recebimento** só fazem sentido com credenciais reais da Meta
(Teste 8); nos testes locais, pule os dois.

### Atualizando de uma versão anterior

Se você já usava uma versão em que o token da Meta ficava no `.env` e no n8n:

1. `docker compose exec api alembic upgrade head` (cria a tabela de configuração).
2. Gere a `CONFIG_CHAVE` e ponha no `.env` (comando em `.env.example`); guarde-a: sem ela os
   segredos salvos não abrem.
3. Defina `API_TOKEN` no `.env` (`openssl rand -hex 32`). Sem ele as rotas `/whatsapp/*` respondem 503.
4. `docker compose up -d api n8n` para recriar os containers com o `.env` novo.
5. Reimporte o workflow (`make n8n-import SLUG=<slug>`) e publique-o de novo. Se aparecerem dois workflows do mesmo tenant (imports antigos sem ID fixo), apague o que não estiver publicado.
6. Em **Painel > Configurações**, preencha token, Phone number ID, WABA, App Secret e telefone do atendente.
7. Na Meta, recadastre o webhook com o **novo verify token** (gerado pelo painel, bloco "Cole isto na Meta").
8. No n8n, apague a credencial antiga **WhatsApp Cloud API**.
9. Remova as variáveis `WHATSAPP_*` do `.env`.

## 5. Roteiro de testes manuais

Faça na ordem. Cada teste isola uma camada; se algo falhar, você sabe onde olhar.

### Teste 1: API sozinha, sem n8n

```bash
curl -s -X POST localhost:8000/mensagens/padaria-joao \
  -H 'Content-Type: application/json' \
  -d '{"telefone":"5511999990000","texto":"que horas abre?","wa_message_id":"teste-1"}'
```

Esperado: `"acao":"responder"` e um texto falando do horário.
Rode **o mesmo comando de novo**: agora vem `"acao":"ignorar"` (idempotência: mesmo `wa_message_id`).

Acrescente `-H "X-API-Key: SEU_TOKEN"` (o `API_TOKEN` do `.env`); sem ele vem 401.

### Teste 2: verificação do webhook (o que a Meta faz no cadastro)

```bash
curl -s "localhost:5678/webhook/whatsapp?hub.mode=subscribe&hub.verify_token=SEU_VERIFY_TOKEN&hub.challenge=4242"
```

Troque `SEU_VERIFY_TOKEN` pelo verify token do bloco **Cole isto na Meta** (passo 4.9). Esperado: `4242`. Agora com token errado:

```bash
curl -s -o /dev/null -w '%{http_code}\n' "localhost:5678/webhook/whatsapp?hub.mode=subscribe&hub.verify_token=errado&hub.challenge=4242"
```

Esperado: `403`. No n8n, aba **Executions**, você vê as duas execuções: em **API verificar token** o `valido` e por qual saída de **Token ok?** cada uma passou.

### Teste 3: mensagem simulada da Meta, com assinatura

O script monta o mesmo JSON da Meta, assina com o App Secret que você salvou no painel (passo 4.9) e faz o POST. O `SECRET` é obrigatório (ele não está mais no `.env`):

```bash
export SECRET=segredo-local   # o App Secret salvo no painel (4.9)
scripts/simular_webhook.sh "que horas vocês abrem?"
```

O `export` vale para este terminal e continua valendo nos testes seguintes; se abrir outro terminal, exporte de novo.

A resposta do curl é só `{"message":"Workflow was started"}`: o n8n respondeu na hora, como a Meta exige.
Agora abra **Executions** e clique na execução mais recente. Clique em cada nó e veja a entrada e a saída:

- **API validar assinatura**: `valida: true`, o `body` da Meta, `atendente_telefone` e `painel_url`.
- **Separar mensagens**: 1 item, a mensagem crua da Meta.
- **Montar pedido da API**: 1 item com `telefone`, `nome`, `texto`, `wa_message_id`.
- **API /mensagens**: `acao: responder` e o texto do bot.
- **API enviar resposta**: **vai dar erro 502**, e isso é esperado sem um token real da Meta salvo no painel. O importante é ver que o fluxo chegou até ali com `{telefone, texto}` certos. Nenhum token aparece nos dados da execução.

Para ver os dados passando ao vivo: no editor, clique **Execute workflow** e rode o script apontando para a Test URL:

```bash
URL=http://localhost:5678/webhook-test/whatsapp scripts/simular_webhook.sh "aceita pix?"
```

### Teste 4: assinatura falsa (alguém fingindo ser a Meta)

```bash
SECRET=chave-errada scripts/simular_webhook.sh "me dá um desconto"
```

Na execução, **API validar assinatura** devolve `valida: false` e **Assinatura ok?** sai pela saída false (que não está ligada a nada): nada mais roda.
Confira que essa mensagem **não** aparece no painel.

### Teste 5: transferência para humano

```bash
scripts/simular_webhook.sh "quero falar com um atendente" 5511988887777 "Maria"
```

Na execução: **API /mensagens** devolve `acao: transferir`. **Tem resposta?** sai por true.
**Avisar atendente?** só sai por true se o telefone do atendente estiver preenchido no painel.

Mande outra mensagem da Maria:

```bash
scripts/simular_webhook.sh "oi, alguém aí?" 5511988887777 "Maria"
```

Agora `acao: aguardar_humano`: o bot fica quieto, e os dois IFs saem por false.

### Teste extra: evento de status

A Meta também avisa quando uma mensagem foi entregue ou lida. Simule com o arquivo de exemplo:

```bash
SECRET=segredo-local   # o App Secret salvo no painel (4.9)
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

Abra http://localhost:8000/painel e faça login com o usuário assinante criado no passo 4.9.

- O filtro **Com humano** mostra Maria e João.
- Abra a Maria, veja o histórico e clique **Devolver para o bot**.
- Mande de novo pela Maria (`scripts/simular_webhook.sh "que horas abre?" 5511988887777 "Maria"`): o bot volta a responder.

### Teste 8: WhatsApp de verdade

Precisa do app na Meta e do túnel HTTPS. O passo a passo está em [`n8n/README.md`](../n8n/README.md).
Ordem: `.env` de infraestrutura (com `make tunel` e `N8N_WEBHOOK_URL`) → credencial `API Atendente` →
Painel > Configurações (dados reais da Meta) → copiar a URL de callback e o verify token do painel para a Meta
(a Meta faz exatamente o Teste 2) → **Ativar recebimento** no painel → mandar mensagem pelo WhatsApp.
A execução deve ficar verde até **API enviar resposta**.

## 6. Quando algo dá errado

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| `webhook "GET whatsapp" is not registered` | Workflow não ativo | Ative o workflow (4.8) |
| Teste 2 dá 403 com o token certo | Verify token diferente do mostrado no painel (ele é gerado, não é `meu-token-local`) | Copie o valor de "Cole isto na Meta" (4.9); veja `valido` na saída de **API verificar token** |
| Para em **Assinatura ok?** com a assinatura certa | App Secret vazio ou diferente do salvo no painel | Confira o App Secret salvo no painel (4.9) e o `SECRET` exportado |
| Erro "access to env vars denied" | Versão do n8n bloqueia `$env` (usado só para `API_URL`) | Confira `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` no compose |
| **API validar assinatura** diz que não há binário | Webhook sem *Raw Body* | No nó POST, *Options > Raw Body* ligado; o campo binário deve se chamar `data` |
| Nó HTTP com aviso vermelho | Credencial não escolhida | Passo 4.7 |
| Qualquer nó HTTP dá 401 | `X-API-Key` diferente do `API_TOKEN` | Ajuste a credencial `API Atendente` |
| API /mensagens dá 500 | Tabelas não criadas | Passo 4.1 |
| **API enviar resposta** dá 502 | A Meta recusou o envio (token vencido ou inválido, número fora da lista) | Veja o `erro` na saída do nó; atualize o token em Painel > Configurações |
| 502 com erro **130497** da Meta | O número de teste dos EUA não pode mandar mensagem para números brasileiros | Use um número de teste brasileiro (ou um número real próprio da Meta) |
| Bot responde "Tive um problema" | IA não configurada ou chave inválida | Passo 4.3 (botão **Testar IA**) |

Logs ao vivo de cada serviço:

```bash
docker compose logs -f api
```

```bash
docker compose logs -f n8n
```
