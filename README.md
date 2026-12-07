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

### Atualização para o agente humano (migrações 0007 a 0009)

Em instalações existentes, depois de `docker compose up -d --build`, rode `make migrate`. As
migrações `0007` (base de conhecimento), `0008` (hora da transferência para atendente) e `0009`
(aprendizados) são obrigatórias.

- O FAQ antigo foi convertido para o texto livre de **Configurações > Informações**.
- O bot só responde sobre o negócio depois que uma árvore for **publicada**. Até lá, ele
  transfere as perguntas sobre o negócio para uma pessoa (o horário de funcionamento ele já
  conhece). Abra Informações, clique em
  **Organizar**, confira o rascunho e **Publique**.
- O seed de demonstração (pizzaria) foi removido; `make seed` só garante a linha de configuração.

## Base de conhecimento e aprendizados

Em **Painel > Configurações > Informações** você mantém tudo o que o bot precisa saber sobre o
negócio (serviços, preços, horários, endereço, pagamento, regras de cancelamento).

1. Escreva ou cole o **texto livre** e salve.
2. Clique em **Organizar**: a IA monta um rascunho em árvore de tópicos.
3. Confira o rascunho, as **lacunas** apontadas e o **alerta de números** (valores e horários
   que estão no texto livre mas faltam no rascunho gerado). Edite os tópicos se precisar.
4. Clique em **Publicar**. O bot só usa a árvore publicada; antes da primeira publicação ele
   transfere as perguntas sobre o negócio para uma pessoa (exceto o horário de funcionamento,
   que o bot já conhece sem precisar publicar).

Configuração do **Organizar** (`.env`): `ORGANIZADOR_MAX_TOKENS` (padrão `16000`, teto de
tokens de saída) e `ORGANIZADOR_TIMEOUT` (padrão `180`, segundos). Alguns provedores e modelos
limitam a saída a menos que isso (por exemplo, modelos da Groq e do Gemini): se o Organizar
falhar com erro 400, diminua `ORGANIZADOR_MAX_TOKENS`.

**Horário de funcionamento** (bloco no topo da aba Informações): dias e horário de abrir e de
fechar. É a fonte única: a agenda só oferece horários dentro dele e o bot recebe o mesmo horário
no prompt (ele vale mais que o texto livre, se os dois discordarem). Vale assim que você clica em
**Salvar horário**, sem precisar publicar. `AGENDA_ABRE`, `AGENDA_FECHA` e `AGENDA_DIAS` do `.env`
só preenchem o valor inicial.

**Duração de cada serviço**: fica no texto livre, junto do preço (ex.: "Limpeza de pele: R$ 120,
60 min"). O bot lê a duração do serviço nas informações e a passa à agenda, que só oferece inícios
em que o serviço inteiro cabe no expediente e está livre. Se a duração de um serviço não estiver
nas informações, o bot não chuta: chama uma pessoa. O **Organizar** mantém duração e preço juntos
e avisa quando falta a duração. No `.env`, `AGENDA_PASSO_MIN` (padrão `30`) é a grade dos inícios
possíveis a partir da hora de abrir, e `AGENDA_DURACAO_MIN` (padrão `60`) é só a duração usada
quando quem agenda não informa uma (por exemplo, chamadas diretas à API REST).

> **Atualizando uma instalação existente:** a migração `0010` (`alembic upgrade head`) copia o
> horário atual do `.env` para o banco (a `0011` remove a duração global que a `0010` criara).
> Depois disso, edite o horário no painel; mudar o `.env` não altera mais nada.

**Proteção contra dados inventados**: o prompt manda o bot copiar endereço, preço, horário etc.
literalmente das informações (ou chamar uma pessoa se não achar). Além disso, antes de enviar uma
resposta, o código confere sem chamar a IA se os **números** dela (endereço, preço, horários)
aparecem nas informações, nos resultados das ferramentas, na conversa ou são uma data próxima
(de ontem a 60 dias); se algum número não tiver origem, a resposta não é enviada e a conversa é
transferida para uma pessoa (nada do texto vai para o log). Limites: nomes sem dígitos (uma rua
inventada) não são pegos, e um número que por acaso exista em outro ponto das informações passa.
Modelos mais fracos inventam mais: se isso acontecer, escolha um modelo mais forte em
**Configurações > IA**. Para o endereço e o contato, o **Organizar** cria nós próprios
("Endereço", "Contato") e avisa quando faltam.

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
