# n8n: webhook do WhatsApp

Para aprender o fluxo nó a nó e testar à mão, veja [docs/guia-n8n.md](../docs/guia-n8n.md).

O n8n cuida do I/O, **só com nós visuais** (nenhum nó Code): recebe o webhook da Meta,
confere a assinatura, traduz o JSON, chama a API e envia a resposta.
A regra de negócio (FAQ, LLM, transferência, agenda) fica no FastAPI.

## Fluxo

```
GET  /webhook/whatsapp -> IF token ok? -> devolve hub.challenge (200) ou 403

POST /webhook/whatsapp -> Crypto (HMAC do corpo) -> IF assinatura ok?
                       -> IF é mensagem? -> Split Out -> Edit Fields -> Filter
                       -> HTTP POST /mensagens
                            -> IF tem resposta?    -> HTTP envia texto pela Cloud API
                            -> IF avisar atendente? -> HTTP avisa ATENDENTE_TELEFONE
```

A Meta recebe 200 na hora (`Respond: Immediately`); o resto roda depois.

## Onde está cada coisa

- `workflows/atendente-whatsapp.json`: **gerado** por `scripts/gerar_workflow.py`.
  Para mudar de vez, edite o gerador e rode `make workflow`. Mudança feita só na tela
  do n8n se perde na próxima importação (você pode exportar e comparar o diff).
- `test/workflow.test.js`: avalia as expressões `{{ }}` de cada nó com dados simulados
  (`node --test n8n/test/`), sem precisar subir o n8n.

## Credentials (criadas na tela do n8n, nunca no JSON)

| Nome | Tipo | Campos |
|---|---|---|
| `API Atendente` | Header Auth | Name `X-API-Key`, Value = `API_TOKEN` do `.env` (vazio se a API estiver aberta) |
| `WhatsApp Cloud API` | Header Auth | Name `Authorization`, Value `Bearer SEU_WHATSAPP_TOKEN` |

Configurações não secretas (`API_URL`, `WHATSAPP_PHONE_NUMBER_ID`, versão da API,
`ATENDENTE_TELEFONE`, `PAINEL_URL`, `WHATSAPP_VERIFY_TOKEN` e `WHATSAPP_APP_SECRET`)
chegam por variável de ambiente (`$env`), definidas no `docker-compose.yml`.

## Configurar (número de teste da Meta)

1. Em developers.facebook.com, crie um app do tipo Business e adicione o produto WhatsApp.
2. Em WhatsApp > Configuração da API, copie o **Phone number ID** para
   `WHATSAPP_PHONE_NUMBER_ID` no `.env` e o **token temporário** para a credencial
   `WhatsApp Cloud API` no n8n. Cadastre até 5 números destinatários (o seu e o do atendente).
3. Em Configurações do app > Básico, copie a **Chave secreta do app** para `WHATSAPP_APP_SECRET`.
4. Defina `WHATSAPP_VERIFY_TOKEN` (qualquer texto).
5. Suba tudo e o túnel:
   ```bash
   docker compose up -d
   make tunel          # imprime https://xxxx.trycloudflare.com
   ```
6. Ponha essa URL em `N8N_WEBHOOK_URL` no `.env` e rode `docker compose up -d n8n`.
7. Importe o workflow (`make n8n-import`), escolha as credenciais nos 3 nós HTTP e ative.
8. Na Meta, em WhatsApp > Configuração > Webhook:
   - URL de callback: `https://xxxx.trycloudflare.com/webhook/whatsapp`
   - Token de verificação: o mesmo de `WHATSAPP_VERIFY_TOKEN`
   - Assine o campo **messages**.
9. Mande "que horas abre?" do seu WhatsApp para o número de teste.

## Limitações

- O quick tunnel muda de URL a cada reinício: repita os passos 6 e 8.
- O token temporário da Meta expira em 24h. Para algo duradouro, use um System User.
- Fora da janela de 24h, a Meta só aceita template aprovado. O aviso ao atendente
  só chega se ele tiver mandado mensagem ao número nas últimas 24h.
- Áudio, imagem e figurinha chegam como "(cliente enviou ... não suportada)".
- A comparação da assinatura no IF não é em tempo constante (o nó Code fazia isso).
  Para um webhook de demo é aceitável; em produção com muito tráfego, vale avaliar.
