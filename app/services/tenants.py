"""Consulta e gestão de tenants (rotas do n8n, do painel e do admin da plataforma)."""
from datetime import date, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import (
    Agendamento,
    Aprendizado,
    Cliente,
    Configuracao,
    Conversa,
    Mensagem,
    NoConhecimento,
    Servico,
    Usuario,
)
from app.models.tenant import StatusTenant, Tenant

# Ordem de exclusão: dependentes antes de quem eles referenciam (nenhuma FK de tenant_id
# tem ondelete=CASCADE), para não violar integridade referencial.
_TABELAS_DEPENDENTES = (
    Mensagem, Aprendizado, Agendamento, Conversa, Cliente, Servico, NoConhecimento,
    Configuracao, Usuario,
)


class TenantInvalido(ValueError):
    """Operação rejeitada; a mensagem é em português e segura para exibir."""


def obter_por_slug(session: Session, slug: str) -> Tenant | None:
    return session.scalar(select(Tenant).where(Tenant.slug == slug))


def criar(session: Session, nome: str, slug: str) -> Tenant:
    nome = (nome or "").strip()
    slug = (slug or "").strip().lower()
    if not nome:
        raise TenantInvalido("Informe o nome do negócio.")
    if not slug:
        raise TenantInvalido("Informe o slug do tenant.")
    if obter_por_slug(session, slug) is not None:
        raise TenantInvalido(f"Já existe um tenant com o slug '{slug}'.")
    tenant = Tenant(nome=nome, slug=slug)
    session.add(tenant)
    session.flush()
    return tenant


def listar(session: Session) -> list[Tenant]:
    return list(session.scalars(select(Tenant).order_by(Tenant.criado_em.desc())))


def mudar_status(session: Session, tenant_id: int, status: StatusTenant) -> Tenant:
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise TenantInvalido("Tenant não encontrado.")
    tenant.status = status
    session.flush()
    return tenant


def trial_expira_em(tenant: Tenant) -> date | None:
    """`None` fora do trial; senão a data em que o trial de `settings.trial_dias` termina."""
    if tenant.status != StatusTenant.trial:
        return None
    return tenant.criado_em.date() + timedelta(days=settings.trial_dias)


def excluir(session: Session, tenant_id: int) -> None:
    """Apaga o tenant e todos os dados ligados a ele. Definitivo, sem volta."""
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise TenantInvalido("Tenant não encontrado.")
    for modelo in _TABELAS_DEPENDENTES:
        session.execute(delete(modelo).where(modelo.tenant_id == tenant_id))
    session.delete(tenant)
    session.flush()
