# Roadmap: plataforma SaaS multi-tenant

Visão do produto: uma plataforma de assinatura para micro-empreendedores. Cada assinante cria a conta,
conecta o próprio WhatsApp e a própria conta Meta pelo painel e usa o atendente para atender os
clientes dele. Um único sistema hospedado atende todos os assinantes.

Hoje o código é de um negócio só (uma linha de configuração, um usuário `admin` no painel, um workflow
no n8n). Os itens abaixo transformam isso em plataforma. Cada um precisa de spec e plano próprios antes
de ser implementado.

## 1. Base multi-tenant

- `tenant_id` em todas as tabelas: clientes, conversas, mensagens, base de conhecimento, agendamentos e configuração
  (a tabela `configuracao` deixa de ter linha única e passa a ter uma linha por assinante).
- Cadastro e login de assinante (e-mail e senha, sessão), no lugar do HTTP Basic com usuário único.
  Cada assinante só enxerga os próprios dados.
- Webhook por assinante: `.../webhook/whatsapp/{assinante}`. Com cada assinante usando o próprio app
  da Meta, a API descobre pelo caminho qual App Secret e verify token usar. O n8n continua com um
  único workflow.
- Deploy num domínio fixo com HTTPS (fim do túnel temporário e da troca de URL na Meta).
- Proteção contra CSRF e limites de requisição pensados para usuários múltiplos.

Com isso já dá para vender aos primeiros assinantes, com configuração manual da Meta assistida.

## 2. Agente LLM por assinante

O plano `docs/superpowers/plans/2026-12-05-agente-llm.md` (em andamento) continua válido: o agente
é o mesmo para todos, mas nome do negócio, base de conhecimento, horários e agenda passam a vir do assinante.

## 3. Assinatura e cobrança

- Planos com limite de mensagens por mês.
- Cobrança recorrente (Asaas ou Mercado Pago).
- Suspensão do bot quando o pagamento atrasa; aviso no painel.
- Custos: conversas da Meta são cobradas na conta Meta do assinante; o LLM (chave Gemini paga) é da
  plataforma e entra no preço do plano.

## 4. Onboarding simples na Meta (Embedded Signup)

O processo manual (app de desenvolvedor, três IDs, token que vence em 24 h, inscrição da WABA pela
API, bloqueio de envio entre países) é inviável para micro-empreendedores.

- Tornar a empresa **Tech Provider** da Meta (verificação da empresa; leva semanas, começar cedo).
- Botão "Conectar WhatsApp" com Embedded Signup: o assinante entra com o Facebook, escolhe ou cria a
  conta e o número, e a plataforma recebe token de longa duração, IDs e inscrição automaticamente.
- Suportar coexistência (número que já está no app WhatsApp Business).
- Com o app da Meta sendo da plataforma: uma URL de webhook e um App Secret para todos, roteamento
  pelo `phone_number_id` de cada mensagem. A configuração manual vira alternativa.

## 5. Google Agenda por OAuth

Trocar o arquivo de conta de serviço por um botão "Conectar Google Agenda" (OAuth por assinante).
Mesma ideia para o Outlook.

## 6. Escala e operação

- Fila com workers para as chamadas ao LLM (picos de mensagens).
- n8n em modo fila (queue mode) se o volume crescer.
- Backups, monitoramento e logs por assinante.
- LGPD: a plataforma é operadora dos dados; termos de uso e acordo de tratamento com o assinante,
  retenção e exclusão de dados por assinante.
