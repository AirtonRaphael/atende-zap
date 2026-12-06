# Atendimento que parece humano, base de conhecimento em árvore e aprendizado — Design

Data: 06/12/2026. Produto: atende-zap (plataforma de assinatura para micro-empreendedores; hoje
instalação de um negócio só, multi-tenant fica para depois, ver `docs/roadmap-saas.md`).

## Intenção e porquê

O assinante quer que o cliente final converse com o negócio sem perceber facilmente que é um bot,
que o bot só fale do que sabe com segurança e que, no resto, uma pessoa assuma pelo portal sem
costura visível. O conhecimento do negócio deve vir de uma fonte única, organizada para gastar
poucos tokens, e melhorar com o uso a partir do que os atendentes humanos respondem.

## Objetivos

1. **Configurações em abas:** menu com abas, em vez de uma página longa. Abas: **Negócio**
   (nome, horário de funcionamento, duração do atendimento, telefone do atendente),
   **Informações do negócio**, **Aprendizados**, **WhatsApp**, **Inteligência artificial**.
2. **Informações do negócio (fonte única):** o dono escreve um texto livre (e/ou cola o que já tem).
   Ao **Salvar**, um **agente organizador** (com a IA do próprio assinante) transforma o texto numa
   **árvore de assuntos** (título + conteúdo, com filhos), que o dono confere e pode editar nó a nó.
3. **Agente consulta a árvore com economia:** o prompt leva só o **índice** (títulos e caminhos);
   o agente abre o galho necessário com a ferramenta `consultar_informacoes(caminho)`. Se a árvore
   inteira for pequena (abaixo de um limite), vai inteira no prompt fixo (em cache), sem navegação.
4. **Fora do contexto ou sem certeza → humano:** se a resposta não estiver explicitamente nas
   informações do negócio ou no resultado das ferramentas, ou o assunto não tiver relação com o
   negócio (ex.: "quanto é 2+2-4/0?"), o agente **não responde o conteúdo**: chama
   `transferir_para_humano(motivo)`.
5. **Tom humano:** sem frases que denunciem robô ("sou um assistente virtual", "vou te passar para um
   atendente", "como IA..."), sem emojis em excesso, sem listas longas em markdown; cumprimento
   coerente com a hora; respostas curtas de WhatsApp. Mensagem de passagem para humano neutra:
   "Só um instante, já te respondo." (sem dizer que mudou quem atende). Mensagem de erro também
   neutra.
6. **Atendente responde pelo portal:** tela de conversa com barra vertical de conversas à esquerda;
   no topo, sempre visíveis, status (bot/humano) e **Devolver para o bot**; no rodapé, sempre visíveis,
   campo de mensagem e **Enviar**; só o histórico rola. A resposta sai pelo mesmo número do WhatsApp.
7. **Aprendizado com aprovação:** ao **Devolver para o bot**, uma chamada à IA lê o trecho atendido
   por humano e gera **aprendizados pendentes** (pergunta do cliente → resposta do humano, com o
   assunto sugerido na árvore). Na aba **Aprendizados**, o dono **aprova** (vira/atualiza um nó da
   árvore) ou **descarta**, em um clique.

## Não objetivos

- Multi-tenant, login por assinante, cobrança (roadmap).
- Aprendizado automático sem aprovação.
- Busca semântica com embeddings / banco vetorial.
- App mobile nativo, notificações push. (O aviso ao atendente por WhatsApp continua como hoje.)
- Mensagens de template (fora da janela de 24 h da Meta).

## Anti-objetivos (falhou mesmo que funcione)

- O agente afirmar algo que não está nas informações do negócio (inventar preço, convênio, horário).
- O cliente receber texto que denuncia robô ou mudança de atendente.
- Custo por mensagem maior que o atual por causa da árvore (ex.: uma chamada extra à IA por mensagem
  só para escolher galho).
- Atendente sem conseguir responder, ou resposta do atendente que não chega e o painel não avisa.
- Um aprendizado entrar na base sem o dono aprovar.

## Restrições

- Stack atual: FastAPI, SQLAlchemy 2 + Alembic (última migração `0006`), Jinja2 com HTTP Basic,
  proteção CSRF dos POSTs do painel (`proteger_csrf`), CSS em `app/static/painel.css`, segredos
  cifrados (`app/core/cripto.py`).
- IA é do assinante (`get_llm(session)` monta por requisição; `IaNaoConfigurada`). Adapters
  OpenAI/Gemini/Groq/Anthropic com `conversar(mensagens, ferramentas, so_texto)`; primeira mensagem
  `system` fica estável (cache do provedor); mensagem bruta do assistente é reenviada sem alteração.
- Limites atuais do agente continuam: histórico 10, 4 rodadas, prazo 45 s, resposta 1000 caracteres,
  20 respostas/hora por conversa; consumo de tokens gravado na mensagem do bot.
- Janela de 24 h da Meta: o atendente só consegue mandar texto livre até 24 h após a última mensagem
  do cliente; fora disso a Meta recusa e o painel deve mostrar o motivo.
- Textos ao cliente e ao assinante em português do Brasil; textos de ajuda do painel curtos e
  explícitos ("o que é" + "Onde:"), no padrão atual.
- Nenhum texto do cliente nem segredo em log (LGPD).
- Commits no nome do usuário, sem trailer de co-autoria e sem menção a Claude.

## Abordagens consideradas

1. **Tela do painel** — escolhida **A**: páginas renderizadas no servidor (Jinja) + JavaScript leve
   para atualizar a conversa e enviar sem recarregar. Descartada B (SPA React): segundo projeto para
   manter, atrasa o resto.
2. **Armazenamento da árvore** — escolhida **A**: tabela de nós (id, pai, título, conteúdo, ordem).
   Edita galho a galho, encaixa aprendizado aprovado no nó certo, pronta para tenant_id. Descartada
   B (JSON num campo): ruim de editar por partes e de concorrência.
3. **Quando organizar** — escolhida **A**: ao Salvar, síncrono, com a IA do assinante; falha mantém
   o texto salvo e avisa. Descartada B (fila em segundo plano): processo extra rodando.
4. **Quando gerar aprendizados** — escolhida **A**: ao Devolver para o bot. Descartada B (lote
   diário): sugestão atrasada.
5. **Economia de tokens com a árvore** — escolhida: índice no prompt + ferramenta
   `consultar_informacoes` dentro do mesmo laço do agente; árvore inteira em cache quando pequena.
   Descartado: uma chamada extra à IA por mensagem para escolher galhos (custa mais que economiza,
   atrasa, e erra galho → transferência indevida).

## Decisões de como (tomadas na conversa)

- Abas no menu de Configurações; barra vertical de conversas; status, Devolver, campo e Enviar
  sempre visíveis (aprovado pelo usuário).
- Atendente escrevendo numa conversa em `bot` **assume** a conversa (vira `humano`, bot para).
- A tela da conversa se atualiza a cada poucos segundos (polling).
- No celular, a barra vertical vira menu que abre e fecha.
- Mensagem de passagem neutra: "Só um instante, já te respondo."
- Aprendizado por aprovação, lista de pendentes com aprovar/descartar.
- **Árvore só vale depois de publicada (decisão do usuário):** o organizador gera uma árvore em
  **rascunho**; o bot continua usando a árvore **publicada** até o dono conferir e clicar em
  **Publicar**. Edições manuais de nó também acontecem no rascunho. Aprovar um aprendizado altera a
  árvore publicada (e o rascunho, se existir), porque o dono já aprovou aquele texto. Antes da
  primeira publicação, o bot não tem informações do negócio e transfere as perguntas sobre o negócio.
  Validação extra do organizador: números (preços, horários, telefones) presentes no texto livre e
  ausentes na árvore são listados para o dono no rascunho, como alerta.

## Calls do designer (o construtor pode ajustar sem mudar o que é construído)

- **Horário de funcionamento por assinante:** `agenda_abre`, `agenda_fecha`, `agenda_dias`,
  `agenda_duracao_min` saem do `.env` e vão para a aba Negócio (tabela `configuracao`), com o `.env`
  só como valor inicial. Motivo: cada negócio tem o seu; hoje o bot ofereceu 09h–18h padrão.
- **Texto-fonte guardado:** o texto livre original fica salvo (`informacoes_texto`) para reorganizar
  depois; a árvore é derivada. Editar um nó à mão não reescreve o texto livre (a árvore passa a ser a
  fonte; reorganizar a partir do texto pede confirmação porque descarta edições manuais).
- **Formato da árvore produzida pelo organizador:** JSON validado (lista de nós com `titulo`,
  `conteudo`, `filhos`), profundidade máxima 3, títulos curtos; o organizador também devolve uma
  lista de **lacunas** ("faltou: formas de pagamento") exibida ao dono. Saída inválida → erro
  amigável, nada substituído.
- **Limite "árvore pequena":** 6.000 caracteres no total → árvore inteira no prompt fixo; acima
  disso, índice + `consultar_informacoes`. Limite máximo do texto livre: 30.000 caracteres.
- **Caminho de nó:** títulos separados por " > " (ex.: "Serviços > Limpeza de pele"), resolvido
  sem diferenciar maiúsculas/acentos; caminho desconhecido devolve `{"erro": ...}` ao modelo com a
  lista de caminhos válidos mais próximos.
- **Regra de certeza no prompt:** responder só com o que está literalmente nas informações/
  ferramentas; em dúvida, perguntar algo de esclarecimento **sobre o negócio** uma vez; se ainda não
  souber, transferir. Assuntos sem relação com o negócio → transferir (não responder o conteúdo).
- **Persona:** o prompt instrui a falar como a equipe do negócio ("a gente", primeira pessoa do
  plural), sem se declarar robô; se o cliente perguntar diretamente "é robô?", não mentir: responder
  de forma curta que é o atendimento automático do negócio e que uma pessoa pode assumir (transfere
  se o cliente quiser). Motivo: honestidade com o consumidor (CDC/LGPD) sem chamar atenção no resto.
- **Envio pelo atendente:** `POST /painel/conversas/{id}/mensagens` (form, CSRF) envia via
  `WhatsAppClient.enviar_texto` direto da API (não passa pelo n8n), grava `Mensagem(origem=humano,
  direcao=saida, wa_message_id=wamid)`; erro da Meta (inclui janela de 24 h, código 131047) volta
  como mensagem em português no painel e a mensagem não é gravada como enviada.
- **Atualização da conversa:** `GET /painel/conversas/{id}/mensagens?depois=<id>` devolve as
  mensagens novas (HTML parcial ou JSON) a cada 4 s; a lista lateral se atualiza a cada 10 s.
- **Aprendizado:** ao Devolver para o bot, se houver mensagens humanas desde a última transferência,
  uma chamada à IA (só texto, sem ferramentas) recebe o trecho (cliente + humano) e o índice da
  árvore, e devolve 0..N sugestões `{pergunta, resposta, caminho_sugerido}`; guardadas em
  `aprendizados` (status pendente/aprovado/descartado, conversa de origem). Falha da IA não impede
  devolver a conversa. Aprovar = anexa ao conteúdo do nó do caminho (cria o nó se não existir);
  o dono pode editar o texto antes de aprovar.
- **Remoção do FAQ:** tabela `faq`, rotas `/faq`, seed da pizzaria e `faq.buscar` saem; uma
  migração converte o FAQ existente em texto livre inicial (para não perder o que o usuário
  cadastrou). O seed passa a criar só a configuração vazia.

- **Salvar texto x Reorganizar (resposta à revisão):** salvar o texto livre e reorganizar são
  ações distintas. "Organizar" roda o organizador sobre o texto livre e **substitui a árvore**; pede
  confirmação quando há edições manuais na árvore desde a última organização. Para não perder
  conhecimento, **aprovar um aprendizado também acrescenta o par pergunta/resposta ao final do texto
  livre** (seção "Aprendizados aprovados"), então reorganizar depois preserva o que foi aprendido.
- **Textos ao cliente em todas as transferências (resposta à revisão):** todos os caminhos que hoje
  dizem "Vou te passar para um atendente" (palavra-chave, duas falhas, limite por hora, IA não
  configurada, ferramenta do agente) passam a usar "Só um instante, já te respondo." Quando o próprio
  cliente pede uma pessoa (palavra-chave/pedido explícito), a variante é "Claro! Só um instante, já te
  respondo." — não é enganoso, porque quem responde em seguida é de fato uma pessoa. A mensagem de
  erro da IA deixa de mandar digitar *atendente*: "Desculpa, não consegui ver isso agora. Pode me
  mandar de novo?" (continua contando falha; na segunda, transfere com o texto neutro).

## O que fica para o construtor

- Nomes de tabelas/colunas, estrutura exata dos templates e CSS.
- Texto exato das instruções do organizador e do extrator de aprendizados (seguindo as regras acima).
- Como testar o polling (endpoint + JS mínimo; teste de integração do endpoint basta).
- Ordem das migrações e compatibilidade com os dados já existentes no Postgres local.

## Teste manual de aceite (o usuário roda)

1. Colar um texto da Nily em Informações do negócio, Salvar, conferir a árvore e as lacunas.
2. Pelo `curl` em `/mensagens`: perguntar algo que está na árvore (responde com tom humano);
   algo fora ("quanto é 2+2?") e algo do negócio que não está ("aceita convênio?") → "Só um instante,
   já te respondo." e conversa vira humano.
3. No painel, responder pela conversa; ver a mensagem chegar (ou o erro da Meta, ex. 130497 com
   número de teste).
4. Devolver para o bot; ver o aprendizado pendente; aprovar; perguntar de novo → o bot responde.
