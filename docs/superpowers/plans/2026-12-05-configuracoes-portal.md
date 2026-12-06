# Configurações do WhatsApp no portal — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O dono do negócio configura o WhatsApp (IDs, token, chave secreta) e os dados do negócio numa página do painel, sem editar `.env` nem credenciais do n8n; trocar o token vencido ou o número vira colar e salvar.

**Architecture:** Uma tabela `configuracao` (linha única) guarda os dados, com token e chave secreta cifrados (Fernet, chave em `CONFIG_CHAVE`). Os segredos nunca saem da API: ela valida a assinatura da Meta, responde à verificação do webhook e envia as mensagens. O n8n continua orquestrando visualmente, mas cada passo sensível vira uma chamada HTTP à API; a única credencial no n8n é `API Atendente`.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, Jinja2, httpx, `cryptography` (Fernet), n8n 2.x, Node `node:test`.

**Spec:** design acordado na conversa de 05/12/2026:
- Página **Configurações** no painel: Phone number ID, ID da conta (WABA), token de acesso, chave secreta do app, verify token (gerado automaticamente), nome do negócio, telefone do atendente.
- Botão **Testar conexão** (consulta o número na Meta e mostra nome/número ou o erro em português).
- Botão **Ativar recebimento** (faz `POST /{waba_id}/subscribed_apps`).
- Bloco **"Cole isto na Meta"** com a URL do webhook e o verify token.
- Segredos cifrados no banco; tela mostra só o final (`…x8D`); campo vazio ao salvar = mantém o atual.
- Trocar configuração não exige reiniciar nada.
- `.env` fica só com infraestrutura.

## Global Constraints

- Executar **antes** do plano `2026-12-05-agente-llm.md` (decisão do usuário). Este plano troca `settings.negocio_nome` pela tabela no painel; o agente, feito depois, já lê da tabela.
- Commits no nome do usuário já configurado no git, **sem** trailer `Co-Authored-By` e sem menção a Claude. Nunca rodar `git config user.*`. Branch `feat/configuracoes-portal` a partir de `feat/models-migration`.
- Ruff: line-length 100, E,F,I,B,UP (ignora UP042).
- Segredos (token, chave secreta, `CONFIG_CHAVE`) nunca em log, em resposta da API, em HTML ou em dados de execução do n8n.
- Rotas JSON novas exigem `X-API-Key` (`exigir_api_key`); páginas novas exigem o login do painel (`autenticar`).
- Workflow do n8n continua só com nós visuais (nenhum nó Code) e continua gerado por `scripts/gerar_workflow.py`.

## Review Focus

1. **Corpo do webhook alterado no caminho** (n8n reserializar o JSON antes de mandar à API): a assinatura tem que ser calculada sobre os bytes crus. O nó HTTP manda o binário `data` do webhook (`rawBody`) e o teste `test_validar_assinatura_bytes_exatos` usa um corpo com espaços e acentos que mudaria se reserializado. **Verificação manual obrigatória no n8n real** (Task 4, Step 6), porque o teste do workflow só avalia expressões.
2. **`CONFIG_CHAVE` ausente ou trocada:** salvar configuração sem chave deve dar erro claro na tela, não 500; chave trocada faz `decifrar` falhar e a tela mostra "Reconfigure o token". Testes `test_salvar_sem_config_chave_mostra_erro` e `test_chave_trocada_nao_quebra_pagina` (Tasks 1 e 3).
3. **Verificação do webhook antes de configurar** (Meta chama o GET com a tabela vazia): responde `valido: false` e o n8n devolve 403, sem 500. Teste `test_verificar_sem_configuracao` (Task 2).
4. **Token vencido na hora de enviar resposta:** `/whatsapp/enviar` responde 502 com `{"erro": "..."}` e loga só o código da Meta; o n8n mostra o nó vermelho. Teste `test_enviar_token_vencido` (Task 2).
5. **Salvar o formulário sem preencher os segredos** (o caso comum: só mudar o nome do negócio) não pode apagar token e chave. Teste `test_salvar_sem_segredos_mantem_os_atuais` (Task 1).

---

## Arquivos

- Create `app/core/cripto.py`: cifrar/decifrar com Fernet.
- Create `app/models/configuracao.py`, `migrations/versions/0004_configuracao.py`.
- Create `app/services/configuracao.py`: obter, atualizar, segredos, máscara.
- Create `app/integrations/whatsapp.py`: cliente da Cloud API.
- Create `app/api/whatsapp.py`: rotas usadas pelo n8n.
- Modify `app/api/painel.py`, `app/templates/base.html`; create `app/templates/configuracoes.html`.
- Modify `app/api/deps.py` (`get_whatsapp_http`), `app/main.py`, `app/core/config.py` (`config_chave`, `painel_url`; remove `negocio_nome`), `app/services/agente.py`.
- Modify `scripts/gerar_workflow.py`, `n8n/workflows/atendente-whatsapp.json` (gerado), `n8n/test/workflow.test.js`, `docker-compose.yml`, `.env.example`, `scripts/simular_webhook.sh`, `docs/guia-n8n.md`, `n8n/README.md`.
- `pyproject.toml`: dependência explícita `cryptography>=42`.

---

### Task 1: Tabela de configuração cifrada

**Files:**
- Create: `app/core/cripto.py`, `app/models/configuracao.py`, `migrations/versions/0004_configuracao.py`, `app/services/configuracao.py`
- Modify: `app/models/__init__.py`, `app/core/config.py`, `pyproject.toml`, `.env.example`
- Test: `tests/unit/test_configuracao.py`

**Interfaces:**
- Produces:
  ```python
  # app/core/cripto.py
  class ChaveAusente(RuntimeError): ...      # CONFIG_CHAVE vazia
  class SegredoIlegivel(RuntimeError): ...   # cifrado com outra chave
  def cifrar(texto: str) -> str
  def decifrar(cifrado: str) -> str

  # app/models/configuracao.py  (tabela "configuracao", sempre id=1)
  class Configuracao(Base):
      id: int
      negocio_nome: str               # String(120)
      atendente_telefone: str         # String(20), "" = sem aviso
      whatsapp_phone_number_id: str   # String(40)
      whatsapp_waba_id: str           # String(40)
      whatsapp_api_versao: str        # String(10), padrão "v23.0"
      whatsapp_verify_token: str      # String(64)
      whatsapp_token_cifrado: str     # Text, "" = não configurado
      whatsapp_app_secret_cifrado: str
      atualizada_em: datetime

  # app/services/configuracao.py
  @dataclass
  class Alteracao:   # campos None = não mexer; segredos "" também = não mexer
      negocio_nome: str | None = None
      atendente_telefone: str | None = None
      whatsapp_phone_number_id: str | None = None
      whatsapp_waba_id: str | None = None
      whatsapp_token: str | None = None
      whatsapp_app_secret: str | None = None

  def obter(session) -> Configuracao        # cria id=1 se faltar: negocio_nome "Meu negócio",
                                            # verify_token = secrets.token_urlsafe(18)
  def atualizar(session, alt: Alteracao) -> Configuracao   # strip em tudo; commit
  def token(cfg) -> str                     # "" se não configurado
  def app_secret(cfg) -> str
  def mascarar(segredo_cifrado: str) -> str # "" | "…" + 4 últimos do texto claro | "ilegível"
  ```
  `Settings.config_chave: str = ""`, `Settings.painel_url: str = "http://localhost:8000"`; `negocio_nome` sai de `Settings`.

- [ ] **Step 1: Testes que falham**

```python
CHAVE = Fernet.generate_key().decode()

@pytest.fixture(autouse=True)
def chave(monkeypatch):
    monkeypatch.setattr(settings, "config_chave", CHAVE)

def test_obter_cria_linha_unica_com_verify_token(session):
    a = obter(session); b = obter(session)
    assert a.id == b.id == 1
    assert len(a.whatsapp_verify_token) >= 20

def test_segredos_ficam_cifrados_no_banco(session):
    atualizar(session, Alteracao(whatsapp_token="EAAsegredo123", whatsapp_app_secret="abc"))
    cfg = obter(session)
    assert "EAAsegredo123" not in cfg.whatsapp_token_cifrado
    assert token(cfg) == "EAAsegredo123" and app_secret(cfg) == "abc"
    assert mascarar(cfg.whatsapp_token_cifrado) == "…e123"

def test_salvar_sem_segredos_mantem_os_atuais(session):
    atualizar(session, Alteracao(whatsapp_token="EAA1"))
    atualizar(session, Alteracao(negocio_nome="Loja X", whatsapp_token=""))
    assert token(obter(session)) == "EAA1"
    assert obter(session).negocio_nome == "Loja X"

def test_salvar_sem_config_chave_mostra_erro(session, monkeypatch):
    monkeypatch.setattr(settings, "config_chave", "")
    with pytest.raises(ChaveAusente):
        atualizar(session, Alteracao(whatsapp_token="EAA1"))

def test_chave_trocada(session, monkeypatch):
    atualizar(session, Alteracao(whatsapp_token="EAA1"))
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    cfg = obter(session)
    assert mascarar(cfg.whatsapp_token_cifrado) == "ilegível"
    with pytest.raises(SegredoIlegivel):
        token(cfg)
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/unit/test_configuracao.py -q`
Expected: FAIL com `ModuleNotFoundError`.

- [ ] **Step 3: Implementar** cripto, modelo, migração `0004` (cria a tabela; `down_revision = "0003"`), serviço, settings e `.env.example` (`CONFIG_CHAVE=` com o comando para gerar: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`; `PAINEL_URL=`).
  Onde o código lia `settings.negocio_nome` (painel), passa a ler `configuracao.obter(session).negocio_nome`.

- [ ] **Step 4: Suíte + migração**

Run: `pytest -q && ruff check . && DATABASE_URL=sqlite:///./tmp-mig.db alembic upgrade head && DATABASE_URL=sqlite:///./tmp-mig.db alembic downgrade 0003 && DATABASE_URL=sqlite:///./tmp-mig.db alembic upgrade head`
Expected: tudo passa; migração sobe, desce e sobe. Apagar `tmp-mig.db` depois.

- [ ] **Step 5: Commit**

```bash
git add app migrations pyproject.toml .env.example tests/unit/test_configuracao.py
git commit -m "feat: configuração do WhatsApp no banco com segredos cifrados"
```

---

### Task 2: Cliente da Cloud API e rotas `/whatsapp` para o n8n

**Files:**
- Create: `app/integrations/whatsapp.py`, `app/api/whatsapp.py`
- Modify: `app/api/deps.py`, `app/main.py`
- Test: `tests/unit/test_whatsapp.py`

**Interfaces:**
- Consumes: `configuracao.obter/token/app_secret` (Task 1).
- Produces:
  ```python
  # app/integrations/whatsapp.py
  class WhatsAppError(Exception):
      def __init__(self, mensagem: str, codigo: int | None = None): ...

  class WhatsAppClient:
      def __init__(self, token: str, phone_number_id: str, versao: str = "v23.0",
                   client: httpx.Client | None = None): ...   # base https://graph.facebook.com
      def enviar_texto(self, telefone: str, texto: str) -> str           # devolve wamid
      def consultar_numero(self) -> dict  # {"numero": display_phone_number, "nome": verified_name}
      def inscrever_app(self, waba_id: str) -> None

  def assinatura_valida(corpo: bytes, cabecalho: str | None, segredo: str) -> bool
      # "sha256=" + HMAC-SHA256 hex; compare_digest; False se segredo ou cabeçalho vazios

  # app/api/deps.py
  def get_whatsapp_http() -> httpx.Client | None   # None = cliente real; testes sobrescrevem
  def criar_whatsapp(cfg: Configuracao, http: httpx.Client | None) -> WhatsAppClient
      # WhatsAppError("WhatsApp não configurado") se faltar token ou phone_number_id
  ```
  Rotas (todas com `exigir_api_key`, prefixo `/whatsapp`):
  - `POST /whatsapp/webhook/verificar` body `{"modo": str, "token": str}` → `{"valido": bool}` (modo `subscribe` e token igual ao `whatsapp_verify_token`, com `compare_digest`).
  - `POST /whatsapp/webhook/validar` corpo cru (qualquer content-type), cabeçalho `X-Hub-Signature-256` → `{"valida": bool, "body": dict | None, "atendente_telefone": str, "painel_url": str}`; `body` só quando válida e JSON parseável.
  - `POST /whatsapp/enviar` body `{"telefone": "^\d{10,15}$", "texto": 1..4096}` → 200 `{"wamid": str}`; `WhatsAppError` → 502 `{"erro": str}`.
  Erros da Meta viram mensagem em português pelo código: `190` "Token da Meta inválido ou vencido", `131030` "Número fora da lista de destinatários do número de teste", `130497` "A Meta bloqueia envio deste número para o país do cliente", `100` "ID do número ou da conta inválido"; outros: `f"Erro da Meta ({codigo})"`.

- [ ] **Step 1: Testes que falham** (Meta simulada com `httpx.MockTransport`; override de `get_whatsapp_http`)

```python
def test_assinatura_valida_e_invalida(): ...
    # corpo b'{"a": "ção"}', segredo "s": cabeçalho certo True; errado, None e segredo "" False

def test_verificar_sem_configuracao(client):
    # tabela vazia de segredos; token qualquer -> {"valido": False}, status 200

def test_verificar_token_certo(client, session):
    # token = obter(session).whatsapp_verify_token -> {"valido": True}; modo "x" -> False

def test_validar_assinatura_bytes_exatos(client, session):
    corpo = '{"entry":  [ {"x": "ação"} ]}'.encode()    # espaços extras de propósito
    # app_secret "s"; header = "sha256=" + hmac(s, corpo) -> valida True e body == {"entry": [{"x": "ação"}]}
    # mesmo corpo com header de json.dumps(json.loads(corpo)) -> valida False, body None

def test_validar_devolve_atendente_e_painel(client, session): ...

def test_enviar_monta_chamada_da_meta(client, session):
    # vê POST /v23.0/{phone_id}/messages, Authorization "Bearer EAA1",
    # json {"messaging_product":"whatsapp","to":"5511...","type":"text","text":{"body":"oi"}}
    # resposta {"messages":[{"id":"wamid.X"}]} -> 200 {"wamid":"wamid.X"}

def test_enviar_token_vencido(client, session):
    # Meta 401 {"error":{"code":190,...}} -> 502 {"erro":"Token da Meta inválido ou vencido"}

def test_enviar_sem_configuracao(client):
    # -> 502 {"erro":"WhatsApp não configurado"}

def test_rotas_exigem_api_key(client, monkeypatch):
    # settings.api_token="t"; sem X-API-Key -> 401 nas 3 rotas
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/unit/test_whatsapp.py -q`
Expected: FAIL com `ModuleNotFoundError`.

- [ ] **Step 3: Implementar** cliente, `assinatura_valida`, deps e rotas; registrar o router em `main.py` com `dependencies=[Depends(exigir_api_key)]`. `validar` lê `await request.body()`.

- [ ] **Step 4: Rodar e ver passar**

Run: `pytest -q && ruff check .`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app tests/unit/test_whatsapp.py
git commit -m "feat: rotas da API para verificar, validar e enviar pelo WhatsApp"
```

---

### Task 3: Página de configurações no painel

**Files:**
- Create: `app/templates/configuracoes.html`
- Modify: `app/api/painel.py`, `app/templates/base.html` (link "Configurações" no topo), `app/static/painel.css`
- Test: `tests/unit/test_painel_config.py`

**Interfaces:**
- Consumes: `configuracao.*` (Task 1), `criar_whatsapp`, `get_whatsapp_http`, `WhatsAppError` (Task 2).
- Produces (todas com `autenticar`):
  - `GET /painel/configuracoes` → formulário. Campos de segredo vêm vazios com o placeholder `mascarar(...)` ("não configurado" se vazio). Bloco "Cole isto na Meta": `{N8N_WEBHOOK_URL}webhook/whatsapp` (de `settings.n8n_webhook_url`, nova setting, padrão `"http://localhost:5678/"`) e o verify token, cada um com botão "Copiar" (JS inline mínimo, `navigator.clipboard`).
  - `POST /painel/configuracoes` (form) → `atualizar`; 303 para `/painel/configuracoes?msg=salvo`. `ChaveAusente` → página 200 com aviso "Defina CONFIG_CHAVE no .env e reinicie a API".
  - `POST /painel/configuracoes/testar` → `consultar_numero`; página com "Conectado: {nome} ({numero})" ou a mensagem do `WhatsAppError`.
  - `POST /painel/configuracoes/ativar` → `inscrever_app(waba_id)`; "Recebimento ativado" ou erro.
  Mensagens de resultado vão por query `?msg=` com valores fixos (`salvo`, `ativado`) ou renderizadas direto na resposta (testar/erros); nunca ecoar texto arbitrário da query no HTML.

- [ ] **Step 1: Testes que falham**

```python
def test_pagina_exige_login(client): ...                  # 401 sem auth
def test_pagina_mostra_mascara_e_nao_o_segredo(client, session):
    # token "EAAsegredo123" salvo -> HTML contém "…e123" e não contém "EAAsegredo123"
def test_salvar_formulario(client, session):
    # POST nome + phone id -> 303; obter(session) reflete; token antigo mantido (campo vazio)
def test_salvar_sem_config_chave_mostra_aviso(client, monkeypatch): ...   # 200 + "CONFIG_CHAVE"
def test_chave_trocada_nao_quebra_pagina(client, session, monkeypatch): ... # 200 + "ilegível"
def test_testar_conexao_ok_e_erro(client, session):
    # Meta mock GET /v23.0/{id} -> {"display_phone_number":"+55 19 ...","verified_name":"Loja"} -> "Conectado: Loja"
    # Meta 401 code 190 -> "Token da Meta inválido ou vencido"
def test_ativar_recebimento(client, session):
    # vê POST /v23.0/{waba}/subscribed_apps -> "Recebimento ativado"
def test_bloco_meta_tem_url_e_verify_token(client, session): ...
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/unit/test_painel_config.py -q`
Expected: FAIL (404 nas rotas).

- [ ] **Step 3: Implementar** rotas e template seguindo o estilo de `lista.html`/`conversa.html` (mesmo `base.html`, mesmo CSS). Inputs de segredo `type="password"` com `autocomplete="off"`.

- [ ] **Step 4: Rodar e ver passar + olhar no navegador**

Run: `pytest -q && ruff check .`
Depois, com a API de pé, abrir `http://localhost:8000/painel/configuracoes`, salvar, testar conexão.
Expected: testes passam; página funciona com o token real.

- [ ] **Step 5: Commit**

```bash
git add app tests/unit/test_painel_config.py
git commit -m "feat: página de configurações do WhatsApp no painel"
```

---

### Task 4: Workflow do n8n lendo tudo da API

**Files:**
- Modify: `scripts/gerar_workflow.py`, `n8n/workflows/atendente-whatsapp.json` (regerado), `n8n/test/workflow.test.js`, `docker-compose.yml`, `.env.example`, `scripts/simular_webhook.sh`, `docs/guia-n8n.md`, `n8n/README.md`

**Interfaces:**
- Consumes: rotas `/whatsapp/*` (Task 2).
- Produces: workflow com estes nós (nomes exatos, usados nos testes JS e no guia):
  - GET: `Webhook verificação (GET)` → `API verificar token` (HTTP POST `{{$env.API_URL}}/whatsapp/webhook/verificar`, body `{modo: $json.query['hub.mode'], token: $json.query['hub.verify_token']}`) → IF `Token ok?` (`$json.valido` true) → `Devolver challenge` (`$('Webhook verificação (GET)').item.json.query['hub.challenge']`, 200) / `Recusar` (403).
  - POST: `Webhook mensagens (POST)` (rawBody) → `API validar assinatura` (HTTP POST `/whatsapp/webhook/validar`, `contentType: "binaryData"`, `inputDataFieldName: "data"`, header `X-Hub-Signature-256: {{ $json.headers['x-hub-signature-256'] }}`) → IF `Assinatura ok?` (`$json.valida`) → IF `É mensagem?` (`$json.body.entry[0].changes[0].value.messages` não vazio) → `Separar mensagens` (Split Out `body.entry[0].changes[0].value.messages`) → `Montar pedido da API` (contatos via `$('API validar assinatura').first().json.body...`) → `Tem texto?` → `API /mensagens` → IF `Tem resposta?` → `API enviar resposta` (POST `/whatsapp/enviar` `{telefone, texto}`); IF `Avisar atendente?` (`acao == transferir` e `$('API validar assinatura').first().json.atendente_telefone` não vazio) → `API avisar atendente` (POST `/whatsapp/enviar` para o atendente, texto com `painel_url` + `/painel/conversas/{conversa_id}`).
  - Some: nó `Calcular assinatura` (Crypto) e a credencial `WhatsApp Cloud API`. Todos os nós HTTP usam só `API Atendente`. `$env` só para `API_URL`.

- [ ] **Step 1: Atualizar os testes JS que falham** (`n8n/test/workflow.test.js`)
  - "segredos": nenhum nó usa credencial além de `API Atendente`; nenhuma expressão cita `$env.` exceto `$env.API_URL`; não existe nó `n8n-nodes-base.crypto`.
  - "verificação": com saída simulada do nó `API verificar token` `{valido: true}` vai para `Devolver challenge`; `{valido: false}` para `Recusar`.
  - "assinatura": `{valida: false, body: null}` para no IF `Assinatura ok?`.
  - "evento de status": `{valida: true, body: <fixture meta_status.json>}` para em `É mensagem?`.
  - "pedido da API": com `body` = `tests/fixtures/meta_texto.json` gera os 4 campos certos.
  - "aviso ao atendente": usa `atendente_telefone` e `painel_url` da saída de `API validar assinatura`.
  - "validar manda o corpo cru": nó `API validar assinatura` tem `contentType == "binaryData"` e `inputDataFieldName == "data"`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `node --test n8n/test/`
Expected: FAIL nos testes alterados.

- [ ] **Step 3: Implementar** no gerador (helper `http` ganha parâmetro opcional `cabecalhos: dict | None` e aceita corpo binário), regerar com `make workflow`, atualizar as notas (sticky notes) para o fluxo novo.
  `docker-compose.yml`: serviço `n8n` fica só com `API_URL` (remove `WHATSAPP_*`, `ATENDENTE_TELEFONE`, `PAINEL_URL`, `N8N_BLOCK_ENV_ACCESS_IN_NODE` continua); serviço `api` recebe `CONFIG_CHAVE`, `PAINEL_URL`, `N8N_WEBHOOK_URL`.
  `.env.example`: remove as variáveis `WHATSAPP_*`/`ATENDENTE_TELEFONE` com comentário "agora em Painel > Configurações".
  `scripts/simular_webhook.sh`: `SECRET` obrigatório por variável de ambiente (a chave não está mais no `.env`); mensagem de uso atualizada.

- [ ] **Step 4: Rodar tudo**

Run: `node --test n8n/test/ && python scripts/gerar_workflow.py --check && pytest -q && ruff check .`
Expected: tudo passa.

- [ ] **Step 5: Atualizar a documentação** `docs/guia-n8n.md` (seções dos nós, credenciais, testes manuais) e `n8n/README.md` (configuração passa a ser: `.env` de infraestrutura → credencial `API Atendente` → Painel > Configurações → colar URL/verify token na Meta → Ativar recebimento).

- [ ] **Step 6: Verificação manual no n8n real** (o usuário roda)

```bash
docker compose up -d --build api n8n
docker compose exec api alembic upgrade head
make n8n-import
```
No n8n: abrir o workflow, conferir `API Atendente` nos nós HTTP, **Publish**. No painel: preencher Configurações, **Testar conexão**, **Ativar recebimento**. Na Meta: verificar o webhook com a URL/verify token do bloco. Mandar mensagem pelo WhatsApp.
Expected: execução verde até `API enviar resposta`; nenhum token aparece nos dados da execução; `SECRET=<chave> URL=... scripts/simular_webhook.sh "oi"` também passa pela validação.

- [ ] **Step 7: Commit**

```bash
git add scripts n8n docker-compose.yml .env.example docs
git commit -m "feat: workflow n8n lê configuração e envia pela API; só uma credencial"
```
