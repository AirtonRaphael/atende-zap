"""Consulta de tenants a partir do slug (rotas do n8n e do painel)."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.tenant import Tenant


def obter_por_slug(session: Session, slug: str) -> Tenant | None:
    return session.scalar(select(Tenant).where(Tenant.slug == slug))
