# Deploy: dev e prod

Este guia documenta `scripts/deploy.sh` e o `docker-compose.prod.yml`. Para o histórico de
atualizações de versões anteriores (migrações obrigatórias, variáveis removidas etc.), veja
"Deploy / atualização" no [README](../README.md#deploy--atualização).

## Dev

```bash
scripts/deploy.sh dev
# ou: make deploy-dev
```

Faz: confere/cria `.env` a partir de `.env.example` (aborta na primeira vez, pra você preencher
`API_TOKEN`, `CONFIG_CHAVE` e `JWT_CHAVE`), `docker compose up -d --build`, espera o Postgres
ficar saudável e roda `alembic upgrade head`. Na primeira vez, rode `make criar-admin` e acesse
`http://localhost:8000/login`.

## Prod

```bash
scripts/deploy.sh prod
# ou: make deploy-prod
```

Usa `docker-compose.prod.yml` (não o `docker-compose.yml` de dev). Faz: confere que existe um
`.env` **de produção** (não é o mesmo arquivo do dev — crie um próprio no servidor), avisa (e
pede confirmação) se `JWT_COOKIE_SECURE=false`, builda só a imagem `api` (`target: prod`), sobe
os serviços com `up -d` (que já recria o container `api` com a imagem nova — não precisa de
restart manual), espera o Postgres ficar saudável e roda `alembic upgrade head`.

Na primeira vez, crie o admin:

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.scripts.criar_admin
```

## Corte automático de trial

Não há scheduler dentro da aplicação: `make verificar-trials` (`python -m
app.scripts.verificar_trials`) suspende tenants cujo trial venceu e lista os que vencem em 1
dia. Precisa ser agendado via **crontab do host**, por exemplo uma vez por dia de manhã:

```bash
scripts/instalar_cron_trials.sh                # todo dia às 8h
scripts/instalar_cron_trials.sh "0 9 * * *"    # horário customizado
```

É idempotente — rodar de novo substitui a entrada antiga em vez de duplicar. Sem o script,
a linha equivalente de crontab é:

```
0 8 * * * cd /caminho/do/projeto && make verificar-trials >> /var/log/atende-trials.log 2>&1
```

Hoje o "aviso" de trial vencendo é só isso: a saída no log do cron (configure `MAILTO=` no
crontab, ou monitore o arquivo de log, se quiser ser avisado) e um banner no `/painel` do
assinante quando faltar 1 dia ou já tiver vencido. Envio de e-mail e aviso por WhatsApp pro
dono do tenant ainda não existem — dependem de configurar SMTP/API de e-mail e um número de
WhatsApp da própria plataforma, que não há hoje.

### O que o `docker-compose.prod.yml` muda em relação ao de dev

- `api`: builda com `target: prod` (sem dependências de dev, sem `--reload`, usuário não-root).
  Sem volume de código montado: roda o código **da imagem**, não do host. `restart: unless-stopped`.
  Porta `8000` publicada pra simplicidade — se o servidor tiver um reverse proxy na frente,
  prefira expor só por ele.
- `postgres`: mesma imagem, mas **sem publicar a porta 5432** (não precisa ser acessível de fora
  da rede do compose) e com volume próprio (`pgdata_prod`), pra não colidir com o volume de dev
  se as duas pilhas rodarem na mesma máquina por engano. `restart: unless-stopped`.
- `n8n`: porta `5678` publicada (precisa da UI pra configurar/importar workflows); se preferir,
  tire a publicação e acesse só via reverse proxy. Volume próprio (`n8ndata_prod`).
  `restart: unless-stopped`.
- Sem o serviço `tunel`: ele é só pra testar em dev sem domínio fixo.

### Variáveis que mudam entre dev e prod

A maioria já está documentada em `.env.example`; aqui só o que muda de fato:

- `JWT_COOKIE_SECURE=true` em produção (cookie de sessão só em HTTPS). Em dev local
  (`http://localhost`), `false`.
- `DATABASE_URL` não precisa ser setada manualmente: o compose (dev e prod) já injeta o valor
  apontando pro serviço `postgres`.
- `PAINEL_URL` e `N8N_WEBHOOK_URL`: em produção, aponte para o domínio público de verdade (não
  `localhost`), depois que o reverse proxy/TLS estiver configurado (veja abaixo).
- Demais variáveis (`API_TOKEN`, `CONFIG_CHAVE`, `JWT_CHAVE`, variáveis da agenda etc.) seguem o
  mesmo significado — só os valores devem ser diferentes (segredos próprios de produção, nunca
  reaproveitados do `.env` de dev).

## O que falta (decisão de infraestrutura, não deste script)

Este script e o compose de prod só preparam os containers numa máquina já disponível. Antes de
ir para produção de verdade, falta decidir e fazer, por conta de quem hospeda:

- **Onde hospedar** (VPS, cloud, etc.) — não há provedor definido ainda.
- **Reverse proxy com TLS** (nginx, Caddy, Traefik...) na frente da porta `8000` (API) e, se for
  expor, da `5678` (n8n). Sem isso, não há HTTPS e `JWT_COOKIE_SECURE=true` quebra o login.
- **Domínio fixo** para a Meta chamar o webhook (em dev isso é resolvido com `make tunel`, que
  não serve para produção).
- Rotina de backup do volume `pgdata_prod`.
