# Atendente WhatsApp com IA

Plataforma SaaS multi-tenant que atende clientes pelo WhatsApp com um agente de IA: entende a
dúvida, consulta os dados reais do negócio, agenda horários na agenda do próprio negócio e
transfere para uma pessoa sempre que não tem certeza. Cada assinante cadastra seu próprio
provedor de IA, conecta seu WhatsApp e cuida do seu negócio pelo painel — um único sistema
hospedado atende todos.

## Como funciona

A cada mensagem do cliente, duas chamadas de IA rodam em sequência, com o código decidindo o
que acontece entre elas — não o modelo:

1. **Recuperador**: um agente analisador lê o conhecimento publicado do negócio (dados
   cadastrados, serviços, horário, base de conhecimento) e devolve a intenção do cliente e os
   trechos que respondem a ela.
2. **Validação**: o código descarta qualquer trecho que não apareça literalmente no
   conhecimento. Pedido de atendimento humano, assunto fora do negócio, pergunta sem resposta
   ou saída inválida não chegam ao agente principal — a conversa vai direto para uma pessoa.
3. **Agente principal**: responde só com o que foi verificado, usa as ferramentas de agenda
   quando preciso, e tem a resposta final checada por uma **guarda de números** antes de ser
   enviada — todo número (preço, telefone, horário) precisa ter origem rastreável nos dados do
   negócio, nos trechos verificados ou na própria mensagem do cliente. Sem origem, não envia.

Isso existe para resolver o problema central de IA em atendimento: evitar que o bot invente
informação (preço, endereço, disponibilidade) que o cliente vai levar a sério.

## Funcionalidades

- **Atendimento multi-tenant**: cada assinante tem sua própria conta, WhatsApp, IA e dados —
  isolados uns dos outros.
- **Painel do assinante**: cadastro de dados do negócio (endereço, serviços, horário,
  pagamento, etc.), base de conhecimento organizada por IA a partir de texto livre, histórico
  de conversas e atendimento manual quando o bot transfere.
- **Painel do administrador**: provisionamento de novos tenants, controle de trial/assinatura
  ativa/suspensa, visão de atividade por tenant.
- **Agenda integrada**: Google Calendar, Outlook/Microsoft 365 ou um provedor fake em memória
  para demonstração sem credenciais.
- **Atendimento humano pelo portal**: quando o bot transfere, o atendente responde direto pela
  tela da conversa, sem precisar do celular.
- **Aprendizados**: respostas dadas por uma pessoa podem ser aprovadas e incorporadas de volta
  à base de conhecimento do bot.

## Stack

- **Backend**: Python 3.12, FastAPI, SQLAlchemy, Alembic
- **Banco**: PostgreSQL (produção) / SQLite em memória (testes)
- **Integração com WhatsApp**: [n8n](https://n8n.io) como orquestrador de webhook
- **Frontend do painel**: HTML server-rendered + Tailwind CSS v4
- **IA**: qualquer provedor compatível (Anthropic, Groq, Gemini, Ollama, etc.) — cadastrado por
  assinante, não fixo no `.env`
- **Infra**: Docker Compose (dev e prod), GitHub Actions (CI)

## Como rodar

```bash
cp .env.example .env
docker compose up --build
curl localhost:8000/health
```

O primeiro acesso ao painel exige um administrador. Para criar o primeiro (bootstrap único,
não existe tela de cadastro):

```bash
make criar-admin
```

A partir do painel de admin (`/admin`) você provisiona o primeiro tenant/assinante; o login do
assinante (`/painel`) e do admin (`/admin`) é feito na mesma tela (`/login`).

## Testes

```bash
make test
```

Roda a suíte inteira em SQLite em memória — não precisa de Postgres. Testes que exigem
Postgres de verdade (migrações completas, índice único parcial) são marcados com `postgres` e
exigem `TEST_DATABASE_URL` apontando para um banco descartável; detalhes em
[docs/arquitetura.md](docs/arquitetura.md). O CI roda os dois conjuntos.

## Documentação

- [docs/arquitetura.md](docs/arquitetura.md) — fronteira de transação e decisões de desenho
- [docs/deploy.md](docs/deploy.md) — deploy em dev e produção (`scripts/deploy.sh`,
  `docker-compose.prod.yml`)
- [docs/guia-n8n.md](docs/guia-n8n.md) — como o workflow do n8n funciona e como testar à mão
- [docs/roadmap-saas.md](docs/roadmap-saas.md) — visão de produto da plataforma multi-tenant

## Licença

Projeto de portfólio pessoal. Sem licença de uso definida — entre em contato antes de reutilizar
em produção.
