# n8n: webhook do WhatsApp

Para aprender o fluxo nó a nó e testar à mão, veja [docs/guia-n8n.md](../docs/guia-n8n.md).

O n8n cuida do I/O, **só com nós visuais** (nenhum nó Code) e **sem guardar segredo da
Meta**: validar a assinatura, conferir o token de verificação e enviar mensagens passam
por rotas da API (`/whatsapp/*`), que lê a configuração salva em Painel > Configurações
(segredos cifrados no banco). A regra de negócio (FAQ, LLM, transferência, agenda) também
fica no FastAPI.

## Fluxo

```
GET  /webhook/whatsapp -> HTTP /whatsapp/webhook/verificar -> IF token ok?
                       -> devolve hub.challenge (200) ou 403

POST /webhook/whatsapp -> HTTP /whatsapp/webhook/validar (corpo cru + X-Hub-Signature-256)
                       -> IF assinatura ok? -> IF é mensagem? -> Split Out -> Edit Fields -> Filter
                       -> HTTP POST /mensagens
                            -> IF tem resposta?     -> HTTP /whatsapp/enviar (resposta ao cliente)
                            -> IF avisar atendente? -> HTTP /whatsapp/enviar (aviso ao atendente)
```

A Meta recebe 200 na hora (`Respond: Immediately`); o resto roda depois.

## Onde está cada coisa

- `workflows/atendente-whatsapp.json`: **gerado** por `scripts/gerar_workflow.py`.
  Para mudar de vez, edite o gerador e rode `make workflow`. Mudança feita só na tela
  do n8n se perde na próxima importação (você pode exportar e comparar o diff).
- `test/workflow.test.js`: avalia as expressões `{{ }}` de cada nó com dados simulados
  (`node --test n8n/test/`), sem precisar subir o n8n.

## Credential e variável (só uma de cada)

| O quê | Valor |
|---|---|
| Credencial `API Atendente` (tipo Header Auth, criada na tela do n8n, nunca no JSON) | Name `X-API-Key`, Value = `API_TOKEN` do `.env` |
| Variável `$env.API_URL` (definida no `docker-compose.yml`) | `http://api:8000` |

Todos os 5 nós HTTP usam essa credencial. Não existe mais a credencial `WhatsApp Cloud API`
nem variáveis `WHATSAPP_*` no n8n.

## Configurar (número de teste da Meta)

1. **`.env` (só infraestrutura):** preencha `API_TOKEN` (`openssl rand -hex 32`),
   `CONFIG_CHAVE` (chave Fernet que cifra os segredos), `JWT_CHAVE` (segredo dos tokens de
   login, `openssl rand -hex 32`), `PAINEL_URL` e `N8N_WEBHOOK_URL`. Suba tudo e o túnel:
   ```bash
   docker compose up -d
   docker compose exec api alembic upgrade head
   make tunel          # imprime https://xxxx.trycloudflare.com
   ```
   Ponha a URL do túnel em `N8N_WEBHOOK_URL` e rode `docker compose up -d api n8n`.
2. **Importe o workflow** (`make n8n-import`), crie a credencial **`API Atendente`** (tabela
   acima), escolha-a nos 5 nós HTTP e **publique** (ative) o workflow.
3. **Painel > Configurações** (http://localhost:8000/painel/configuracoes): na Meta, em
   WhatsApp > Configuração da API, copie o **Phone number ID** e o **token**; em
   Configurações do app > Básico, copie a **Chave secreta do app**; informe o telefone do atendente
   e clique **Salvar**. O **verify token** não é digitado: o painel gera um e o mostra no bloco
   "Cole isto na Meta". Use **Testar conexão**.
4. **Cole na Meta** (WhatsApp > Configuração > Webhook) a **URL de callback** e o **verify token**
   mostrados no bloco "Cole isto na Meta" do painel. Assine o campo **messages**.
5. No painel, clique **Ativar recebimento**.
6. Mande "que horas abre?" do seu WhatsApp para o número de teste.

## Atualizando de uma versão anterior

Já usava o token da Meta no `.env`/n8n? Siga "Atualizando de uma versão anterior" em
[docs/guia-n8n.md](../docs/guia-n8n.md#atualizando-de-uma-versão-anterior) (migration, `CONFIG_CHAVE`,
`API_TOKEN`, reimportar o workflow, novo verify token na Meta).

## Limitações

- O quick tunnel muda de URL a cada reinício: repita o passo 1 (`N8N_WEBHOOK_URL`) e o 4.
- O token temporário da Meta expira em 24h: atualize em Painel > Configurações.
  Para algo duradouro, use um System User.
- Fora da janela de 24h, a Meta só aceita template aprovado. O aviso ao atendente
  só chega se ele tiver mandado mensagem ao número nas últimas 24h.
- Número de teste dos EUA não envia para número brasileiro (erro 130497 da Meta): use um
  número brasileiro como destinatário/remetente.
- Áudio, imagem e figurinha chegam como "(cliente enviou ... não suportada)".
