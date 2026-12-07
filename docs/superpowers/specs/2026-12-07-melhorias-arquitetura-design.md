# Melhorias de arquitetura e operação — Design

Data: 07/12/2026. Origem: avaliação de boas práticas feita sobre o código da branch
`feat/horario-funcionamento` (≈5.200 linhas em `app/`, ≈740 testes, FastAPI + SQLAlchemy 2 +
Alembic + Jinja2, LLM atrás de interfaces, n8n como borda do WhatsApp).

## Intenção e porquê

O produto passa de "um negócio, uma instalação" para a base de um SaaS multi-tenant
(`docs/roadmap-saas.md`). A avaliação mostrou uma base boa em testes, segurança e disciplina de
revisão, e dívidas que já causaram bugs reais ou que impedem operar em produção. Este trabalho
quita as dívidas na ordem do retorno, sem mudar comportamento visível ao cliente final.

## Objetivos

1. **Postgres no CI.** Hoje os testes rodam só em SQLite, mas o produto roda em Postgres; o índice
   único parcial, as migrações e a corrida de reserva só foram verificados em SQLite/simulação.
2. **Imagem de produção.** O `Dockerfile` é de desenvolvimento (dependências de dev, `--reload`,
   root). Precisa de um alvo de produção separado, com verificação no CI.
3. **Observabilidade mínima.** ID de requisição em todo log, log estruturado opcional e, principal:
   o **motivo de cada transferência para humano** registrado (tipo, nunca texto do cliente) e
   mostrado no painel. Diagnosticar "por que transferiu?" hoje exige adivinhar.
4. **Aviso de configuração.** O painel avisa quando o bot não consegue operar por falta de
   cadastro (nenhum serviço, endereço vazio, IA não configurada).
5. **Fronteira de transação única.** `session.commit()` está espalhado em serviços e rotas
   (11 arquivos) e já causou bugs (aprovação de aprendizado em dois passos, corrida na reserva).
   Regra nova: serviços não confirmam; a rota (borda) confirma uma vez. Exceções documentadas.
6. **Camada de painel enxuta.** `painel.py` e `painel_config.py` (552 linhas) consultam o banco e
   concentram regra de tela. Extrair serviços e dividir o módulo de configuração.
7. **Configuração injetada.** Serviços leem `settings` direto (agenda, agente, horário). Passam a
   receber parâmetros por argumento, com padrão vindo de `settings`.
8. **Tipagem estática gradual.** mypy no CI com baseline, para novo código nascer tipado.

## Não objetivos

- Multi-tenant, login por assinante, cobrança (roadmap).
- Async/fila para a chamada de IA (fica para quando houver carga que o exija).
- Separar prompts em módulos próprios; refatorar o pipeline do agente (comportamento já testado
  e recém-revisado).
- Métricas/tracing externos (Prometheus, OpenTelemetry).
- Mudar textos ao cliente, regras do agente ou o contrato das rotas existentes.

## Anti-objetivos (falhou mesmo que funcione)

- Uma escrita deixar de ser confirmada porque o `commit` saiu do serviço e a rota esqueceu.
- Qualquer log, evento ou motivo de transferência carregar texto do cliente ou da resposta (LGPD).
- A imagem de produção subir sem uma dependência de runtime, ou com `--reload`.
- CI instável por depender de Postgres (precisa ser determinístico).
- Mudança de comportamento observável em URLs, formulários, JSON ou textos do bot.

## Restrições

- Stack atual; Alembic na `0013`; SQLite continua sendo o banco dos testes rápidos locais.
- Sem venv no host: comandos no container da API (`docker compose exec -T api ...`).
- Commits sem trailer de co-autoria e sem menção a IA; nada de `.env`/`.superpowers/` commitado.
- Textos de interface e de erro em português do Brasil.

## Decisões

- **Transação:** a borda é a rota. Descartada a opção "commit no fim da dependência
  `get_session`": a ordem entre a resposta HTTP e o commit varia por versão do FastAPI, e um erro
  de commit viraria resposta 200. Serviços usam `flush()` quando precisam de ids.
  Exceções documentadas em `docs/arquitetura.md`: `conversa.processar` (confirma a mensagem do
  cliente antes de chamar o agente, que leva segundos) e `agenda.agendar` (reserva a linha, cria o
  evento no provedor e só então confirma).
- **Motivo de transferência:** enum fixo `MotivoTransferencia` guardado em
  `conversas.transferida_motivo` (String(40)) e logado como valor do enum; nunca texto livre.
- **Parâmetros:** dataclasses imutáveis `ParametrosAgenda` / `ParametrosAgente` em
  `app/core/parametros.py`, com `daqui_de_settings()`; funções recebem `parametros=None` e usam o
  padrão quando omitido (compatível com os chamadores atuais).
- **Postgres no CI:** serviço `postgres:16` no job; testes marcados `@pytest.mark.postgres`
  rodam só quando `TEST_DATABASE_URL` existe; o resto da suíte continua em SQLite.
- **Imagem:** alvos `dev` (atual, usado pelo compose) e `prod` (multi-stage, sem extras de dev,
  usuário não-root, sem `--reload`).
