# n8n: webhook do WhatsApp

Para aprender o fluxo nó a nó e testar à mão, veja [docs/guia-n8n.md](../docs/guia-n8n.md).

O n8n cuida só de I/O: recebe o webhook da Meta, chama a API e envia a resposta.
A regra de negócio fica no FastAPI.

## Fluxo

```
GET  /webhook/whatsapp  -> Checar verify token -> devolve hub.challenge (200) ou 403
POST /webhook/whatsapp  -> valida X-Hub-Signature-256 -> normaliza -> POST /mensagens
                        -> acao responder/transferir: envia texto pela Cloud API
                        -> acao transferir: avisa ATENDENTE_TELEFONE com link do painel
```

A Meta recebe 200 na hora (`responseMode: onReceived`); o resto roda depois.

## Onde está o código

- `src/whatsapp.js`: lógica dos nós Code (desafio, assinatura, normalização, envio).
- `test/`: testes com `node --test`, inclusive rodando o código dos nós do workflow gerado.
- `workflows/atendente-whatsapp.json`: **gerado**. Não edite no n8n e exporte por cima:
  mude o JS e rode `make workflow` (ou `python scripts/gerar_workflow.py`).

## Configurar (número de teste da Meta)

1. Em developers.facebook.com, crie um app do tipo Business e adicione o produto WhatsApp.
2. Em WhatsApp > Configuração da API, copie o **token temporário** e o **Phone number ID**
   para `WHATSAPP_TOKEN` e `WHATSAPP_PHONE_NUMBER_ID` no `.env`. Cadastre até 5 números
   destinatários (o seu e o do atendente).
3. Em Configurações do app > Básico, copie a **Chave secreta do app** para `WHATSAPP_APP_SECRET`.
4. Defina `WHATSAPP_VERIFY_TOKEN` (qualquer texto) e `API_TOKEN` (`openssl rand -hex 32`).
5. Suba tudo e o túnel:
   ```bash
   docker compose up -d
   make tunel          # imprime https://xxxx.trycloudflare.com
   ```
6. Ponha essa URL em `N8N_WEBHOOK_URL` no `.env` e rode `docker compose up -d n8n`.
7. Importe e ative o workflow: `make n8n-import`, depois abra http://localhost:5678 e ative.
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
