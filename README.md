# Atendente WhatsApp com IA

Em construção. Plano: `../plano-projeto1-atendente-whatsapp.md`.

```bash
cp .env.example .env
docker compose up --build
curl localhost:8000/health
```

## Testes

- `make test`: suíte inteira. Roda em SQLite em memória; não precisa de Postgres.
- Testes de Postgres (migrações completas, índice único parcial) ficam marcados com
  `postgres`. Rodam só com `TEST_DATABASE_URL` apontando para um banco **descartável cujo nome
  termina em `test`**, porque o teste apaga o schema `public` antes de cada caso:

  ```bash
  docker compose exec -T -e TEST_DATABASE_URL=postgresql+psycopg://atende:atende@postgres:5432/atende_test api pytest -m postgres
  ```

  O banco `atende_test` precisa existir antes: `docker compose exec -T postgres psql -U atende -d atende -c "CREATE DATABASE atende_test"`.
  O CI roda os dois conjuntos.

## CSS do painel (Tailwind)

O visual do painel e do admin usa Tailwind CSS v4, compilado para `app/static/painel.css`
a partir de `app/static/src/input.css` (tokens de cor e tema em `@theme`, não há
`tailwind.config.js` — é a config nativa em CSS do Tailwind v4). Sem Node/npm: usa o
binário standalone do Tailwind.

```bash
mkdir -p .bin
curl -sL https://github.com/tailwindlabs/tailwindcss/releases/latest/download/tailwindcss-linux-x64 -o .bin/tailwindcss
chmod +x .bin/tailwindcss
./scripts/build_css.sh          # build único (minificado)
./scripts/build_css.sh watch    # recompila a cada alteração, durante o desenvolvimento
```

`app/static/painel.css` é gerado — não edite à mão, edite `app/static/src/input.css`
e rode o build de novo. O arquivo compilado é commitado, então produção não precisa
do binário nem do build.

## Imagem de produção

`docker build --target prod -t atende:prod .` gera a imagem sem dependências de dev, sem
`--reload`, com usuário não-root (uid 10001). Ela não roda migrações: aplique `alembic upgrade head`
antes de subir a versão nova. O compose usa o alvo `dev`.

## Deploy / atualização

Deploy automatizado (dev e prod, via `scripts/deploy.sh` / `make deploy-dev` / `make deploy-prod`):
veja [docs/deploy.md](docs/deploy.md).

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

### Atualização para o agente humano (migrações 0007 a 0009)

Em instalações existentes, depois de `docker compose up -d --build`, rode `make migrate`. As
migrações `0007` (base de conhecimento), `0008` (hora da transferência para atendente) e `0009`
(aprendizados) são obrigatórias.

- O FAQ antigo foi convertido para o texto livre de **Configurações > Informações**.
- O bot só responde sobre o negócio depois que uma árvore for **publicada**. Até lá, ele
  transfere as perguntas sobre o negócio para uma pessoa (os Dados do negócio ele já
  conhece). Abra Informações, clique em
  **Organizar**, confira o rascunho e **Publique**.
- O seed de demonstração (pizzaria) foi removido; `make seed` só garante a linha de configuração.

## Painel do administrador (multi-tenant)

A plataforma tem dois perfis de usuário: `assinante` (dono de um negócio, acessa `/painel`) e
`admin` (dono da plataforma, acessa `/admin`). Os dois fazem login na mesma tela (`/login`); o
backend redireciona pelo `role` do usuário autenticado.

Para criar o primeiro admin (não existe tela de cadastro, é bootstrap único):

```
make criar-admin
```

ou diretamente: `docker compose exec api python -m app.scripts.criar_admin --email dono@exemplo.com --senha "..."`.
Sem os argumentos, o comando pergunta interativamente. Rejeita e-mail já cadastrado.

Em `/admin` o administrador:

- vê o dashboard com a contagem de tenants por status (`trial`/`ativo`/`suspenso`);
- lista todos os tenants (`/admin/tenants`) e provisiona um novo (nome, slug, e-mail e senha
  do primeiro assinante) numa única operação — o tenant nasce em `trial`;
- abre o detalhe de um tenant (`/admin/tenants/{id}`) e muda o status (é o botão de
  licença/assinatura: promova para `ativo` depois de confirmar o pagamento, ou suspenda para
  cortar o acesso — um tenant `suspenso` não consegue mais entrar em `/painel`).

## Dados do negócio e base de conhecimento

São duas telas com papéis diferentes:

- **Painel > Configurações > Dados do negócio** é a **fonte autoritativa**. O que é importante e
  fácil de errar fica em formulário: endereço, ponto de referência, link do mapa, telefone,
  Instagram, site, formas de pagamento, cancelamento e remarcação, tolerância de atraso,
  convênios, estacionamento, **horário de funcionamento** e a tabela de **serviços** (nome,
  preço, duração, descrição e ativo). O bot recebe esses dados no prompt, antes de tudo, e eles
  valem mais do que o texto livre. Vale assim que você clica em salvar, sem precisar publicar.
  Campo vazio aparece para o bot como "(não cadastrado)": se o cliente perguntar por ele, o bot
  transfere para uma pessoa em vez de inventar.
- **Painel > Configurações > Informações** é o **complemento**: texto livre organizado em
  árvore para dúvidas frequentes, preparo, cuidados e explicações.

Em **Informações**:

1. Escreva ou cole o **texto livre** e salve.
2. Clique em **Organizar**: a IA monta um rascunho em árvore de tópicos.
3. Confira o rascunho, as **lacunas** apontadas (assuntos comuns que o texto não cobre) e o
   **alerta de números** (valores e horários que estão no texto livre mas faltam no rascunho
   gerado). Edite os tópicos se precisar.
4. Clique em **Publicar**. O bot só usa a árvore publicada; antes da primeira publicação ele
   transfere as perguntas que dependem dela para uma pessoa (os Dados do negócio ele já conhece
   sem precisar publicar).

Configuração do **Organizar** (`.env`): `ORGANIZADOR_MAX_TOKENS` (padrão `16000`, teto de
tokens de saída) e `ORGANIZADOR_TIMEOUT` (padrão `180`, segundos). Alguns provedores e modelos
limitam a saída a menos que isso (por exemplo, modelos da Groq e do Gemini): se o Organizar
falhar com erro 400, diminua `ORGANIZADOR_MAX_TOKENS`.

**Horário de funcionamento** (aba Dados do negócio): dias e horário de abrir e de fechar. É a
fonte única: a agenda só oferece horários dentro dele e o bot recebe o mesmo horário no prompt.
`AGENDA_ABRE`, `AGENDA_FECHA` e `AGENDA_DIAS` do `.env` só preenchem o valor inicial.

**Serviços** (aba Dados do negócio): a duração de cada serviço vem da tabela, não mais do texto
livre. O bot só agenda serviço que esteja na tabela: ele passa o nome do serviço às ferramentas e
a agenda usa a duração cadastrada, oferecendo só inícios em que o serviço inteiro cabe no
expediente e está livre. Pedido de serviço fora da lista vai para uma pessoa. Preço vazio vira
"sob consulta". No `.env`, `AGENDA_PASSO_MIN` (padrão `30`) é a grade dos inícios possíveis a
partir da hora de abrir, e `AGENDA_DURACAO_MIN` (padrão `60`) é só a duração usada quando quem
agenda não informa uma (por exemplo, chamadas diretas à API REST).

> **Atualizando uma instalação existente:** rode `make migrate`. A migração `0010` copia o
> horário atual do `.env` para o banco (a `0011` remove a duração global que a `0010` criara) e a
> `0012` cria o campo dos dados do negócio e a tabela de serviços. A `0013` cria um índice único
> parcial (uma reserva confirmada por horário de início) e guarda o nome do serviço em cada
> agendamento; se já houver duas reservas confirmadas no mesmo início, ela para antes de alterar
> o banco e lista os horários repetidos (cancele as repetidas e rode de novo). O índice só barra
> pedidos simultâneos com o MESMO início; duas reservas simultâneas com inícios diferentes que
> se sobrepõem (10:00-11:00 e 10:30-11:30) ainda podem passar. **Cadastre os serviços** em
> Dados do negócio: enquanto a tabela estiver vazia, o bot não agenda e transfere os pedidos de
> agendamento para uma pessoa. O horário agora fica em Dados do negócio (saiu de Informações); o
> endereço e o contato que estavam no texto livre devem ser copiados para o formulário, que é o
> que o bot trata como oficial.

**Como o bot responde (recuperador + agente principal)**: a cada mensagem do cliente rodam duas
chamadas de IA, em sequência:

1. O **recuperador** (um agente analisador) recebe o conhecimento completo do negócio (Dados do
   negócio, serviços, horário e a árvore **publicada**; nunca o rascunho), as últimas 4 mensagens
   e a mensagem atual, e devolve em JSON a intenção (saudação, informação, agendamento, humano ou
   fora do contexto), os campos do formulário pedidos e os trechos da base que respondem.
2. O **código** valida essa saída: trecho que não aparece literalmente no conhecimento é
   descartado, campo desconhecido é ignorado. Quem decide é o código, não o modelo: pedido de
   pessoa, assunto fora do negócio, pergunta sem resposta nos dados ou JSON inválido (conta como
   falha; duas seguidas transferem) não chegam ao agente principal, e a conversa vai para uma
   pessoa. Vale para qualquer intenção: se o cliente pede um campo (por exemplo o endereço) que
   está vazio nos Dados do negócio e o recuperador não trouxe nenhum trecho válido da árvore
   publicada, a conversa também vai para uma pessoa, mesmo numa mensagem como "oi, qual o
   endereço?". Se o campo está vazio mas há um trecho literal válido da árvore, esse trecho
   serve de evidência. O valor do formulário vence quando os dois existem; o trecho da árvore é
   o plano B. Mensagens mistas ("quero marcar e onde fica?") são tratadas como informação, e o
   agente principal ainda recebe as ferramentas de agenda.
3. O **agente principal** só recebe os trechos verificados, os dados confirmados e os resultados
   das ferramentas. Se a pergunta era de informação e a resposta não traz o valor exato do campo
   pedido e **cadastrado** (endereço, telefone etc.), o código troca a resposta por uma
   frase-modelo com o valor cadastrado (se o cliente acabou de agendar, a confirmação é mantida).
4. Antes de enviar, a **guarda de números** confere sem chamar a IA se cada número da resposta
   (endereço, preço, horário) está nos dados do negócio, nos trechos verificados, nos resultados
   das ferramentas ou nas mensagens do cliente (as respostas do próprio bot não valem), ou se é
   uma data real entre ontem e 60 dias à frente. Valores equivalem entre formatos (R$ 120,00 e
   120; 9:00 e 9h; 1.200 e 1200). Se algum número não tiver origem, a resposta não é enviada e a
   conversa vai para uma pessoa (se um horário já tinha sido agendado, o cliente recebe a
   confirmação dele). Nada do texto vai para o log, só ids e contagens.

**Custo e limites**: o recuperador é **uma chamada extra de IA por mensagem** (o consumo dele
entra na soma de tokens da resposta). Como o conhecimento vai inteiro e sempre no começo do
prompt dele, o cache do provedor o reaproveita entre mensagens. A árvore publicada vai
inteira ao recuperador: bases muito grandes (dezenas de milhares de caracteres)
encarecem cada mensagem. O recuperador tem prazo próprio (15 s, sem retentativa na Anthropic) e pede saída JSON
onde o provedor suporta; cada rodada do agente principal só começa se sobrar o timeout do LLM
nos 45 s totais (o n8n espera 60 s; na Anthropic a retentativa automática do agente principal
pode, no pior caso, passar disso). O limite de 20 respostas por hora e as palavras-chave
de pedido de pessoa continuam valendo (o recuperador conta no prazo). Limites da guarda: só
números e campos pedidos são conferidos; um nome de rua inventado sem dígitos ou um número que
coincide com outro legítimo passam. O agendamento só reserva com o nome **exato** do serviço do
catálogo: se o bot passar um nome aproximado, a ferramenta não reserva e devolve o serviço
resolvido para o cliente confirmar. Modelos mais fracos inventam mais: se isso acontecer,
escolha um modelo mais forte em **Configurações > IA**.

**Aprendizados** (aba Aprendizados): quando uma pessoa atende e depois clica em **Devolver para
o bot**, as respostas dela viram aprendizados pendentes. Você aprova (podendo editar o texto) ou
descarta. O aprovado entra na árvore publicada e também no texto livre, em "Aprendizados
aprovados:". Nada chega ao bot sem a sua aprovação.

## Atendimento pelo portal

Quando uma conversa está com um atendente, ele responde direto pela tela da conversa no painel,
sem usar o celular. O cabeçalho e o campo de mensagem ficam fixos.

- O WhatsApp só permite resposta livre até 24 h depois da última mensagem do cliente. Passado
  esse prazo, o envio é recusado com o aviso em português "Passaram mais de 24 h desde a última
  mensagem do cliente...".
- Responder numa conversa que ainda está com o bot assume a conversa: ela passa para o atendente.
- A conversa aberta atualiza a cada 4 s e a lista lateral a cada 10 s, sem recarregar a página.
