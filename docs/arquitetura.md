# Arquitetura: fronteira de transação

## Regra

Serviços (`app/services/`) não confirmam (`session.commit()`): só mutam objetos e usam
`session.flush()` quando precisam de um id antes de continuar. A rota (a borda, em
`app/api/`) confirma uma única vez, depois que todas as operações da requisição deram certo.
Se algo levanta excessão no meio, nada foi confirmado: o fechamento da sessão (`get_session`,
em `app/db/session.py`) desfaz a transação em aberto.

Isso evita o bug de duas gravações em passos separados — uma confirmada, a outra esquecida —
que já aconteceu na aprovação de aprendizado (árvore de conhecimento, texto livre e status
do aprendizado eram três `commit()` em sequência; um deles podia falhar sozinho).

## Exceções documentadas

Quatro funções de serviço confirmam por conta própria, porque são a própria fronteira da
operação (chamadas direto por um adaptador externo, não por uma rota HTTP comum) ou porque a
operação tem uma ordem que depende de um sistema de fora:

- **`app/services/conversa.py:processar`** (e o `_responder_bot` que ele chama). É chamado
  pela rota de mensagens (`app/api/mensagens.py`), mas confirma a mensagem do cliente antes de
  chamar o agente de IA, que pode levar segundos — se o processo cair durante essa chamada, a
  mensagem do cliente já está salva e não se perde. A resposta do bot é um segundo commit,
  deliberado.
- **`app/services/agenda.py:agendar`**. Reserva a linha (índice único em `inicio`), cria o
  evento no provedor de calendário e só então confirma; se o provedor falhar, desfaz a reserva
  (`rollback`) para não travar o horário. Se o `commit` final falhar depois do evento criado,
  tenta apagar o evento para não deixá-lo órfão.
- **`app/services/configuracao.py:obter`**. Cria a linha única de configuração (singleton) na
  primeira leitura, se ainda não existir. Confirma ali mesmo e trata `IntegrityError` (duas
  requisições simultâneas criando a linha) com um `rollback` e uma releitura. É chamado por
  toda tela do painel, inclusive leituras puras; não dá para empurrar esse commit para a rota
  sem tocar em todo chamador.

Qualquer outro `session.commit()` dentro de `app/services/` é um erro: o teste
`tests/unit/test_fronteira_transacao.py` falha a suíte se aparecer um novo.

## Duas gravações deliberadas numa mesma rota

Duas rotas confirmam duas vezes de propósito, não por descuido:

- **`POST /painel/conversas/{id}/mensagens`**: confirma a transferência para humano antes de
  chamar a API da Meta (para a conversa ficar marcada mesmo se o envio falhar), e confirma de
  novo depois de gravar a mensagem enviada.
- **`POST /painel/configuracoes/informacoes/organizar`**: confirma o texto livre colado pelo
  dono antes de perguntar se pode sobrescrever um rascunho editado manualmente (a pergunta pode
  interromper o fluxo sem perder o texto), e confirma de novo depois de organizar e gravar o
  rascunho.
