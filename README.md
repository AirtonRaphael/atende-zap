# Atendente WhatsApp com IA

Em construção. Plano: `../plano-projeto1-atendente-whatsapp.md`.

```bash
cp .env.example .env
docker compose up --build
curl localhost:8000/health
```

## Deploy / atualização

Ao atualizar uma instalação que já está no ar para a versão com o agente de IA:

1. Reconstrua a imagem e suba os serviços: `docker compose up -d --build`.
2. Rode as migrações: `make migrate`. As migrações `0005` (IA do assinante) e `0006`
   (consumo de tokens) são obrigatórias; sem elas a API quebra ao ler a configuração.
3. Cada assinante cadastra provedor, modelo e chave de API em **Painel > Configurações**
   e usa **Testar IA**. Até isso ser feito, toda conversa é transferida para um atendente.
4. As variáveis antigas `LLM_PROVIDER`, `GROQ_API_KEY`, `GROQ_MODEL`, `OLLAMA_URL` e afins
   são ignoradas: pode apagá-las do `.env`.
5. O serviço Ollama saiu do Compose. Remova o volume órfão:
   `docker volume rm atendente-whatsapp_ollama` (o prefixo é o nome do projeto no Compose;
   confira com `docker volume ls`).
6. Reimporte o workflow do n8n (`make n8n-import`): o nó **API /mensagens** agora espera
   até 60 s, porque o agente pode fazer várias chamadas ao modelo.
