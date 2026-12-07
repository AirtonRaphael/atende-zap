from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import exigir_tenant_ativo_slug
from app.db.session import get_session
from app.models import Cliente, Conversa
from app.models.conversa import StatusConversa
from app.models.tenant import Tenant
from app.schemas.conversa import ConversaOut
from app.services import handoff

router = APIRouter(prefix="/conversas", tags=["conversas"])
SessionDep = Annotated[Session, Depends(get_session)]
TenantDep = Annotated[Tenant, Depends(exigir_tenant_ativo_slug)]


def _out(conversa: Conversa, cliente: Cliente) -> ConversaOut:
    return ConversaOut(
        id=conversa.id,
        cliente_id=cliente.id,
        telefone=cliente.telefone,
        nome=cliente.nome,
        status=conversa.status,
        atualizada_em=conversa.atualizada_em,
    )


@router.get("/{tenant_slug}", response_model=list[ConversaOut])
def listar(
    session: SessionDep, tenant: TenantDep, status: StatusConversa | None = None
) -> list[ConversaOut]:
    """Mais recentes primeiro. `?status=humano` = fila do atendente."""
    stmt = (
        select(Conversa, Cliente)
        .join(Cliente, Cliente.id == Conversa.cliente_id)
        .where(Conversa.tenant_id == tenant.id)
        .order_by(Conversa.atualizada_em.desc(), Conversa.id.desc())
    )
    if status is not None:
        stmt = stmt.where(Conversa.status == status)
    return [_out(c, cli) for c, cli in session.execute(stmt)]


def _conversa_do_tenant(session: Session, tenant: Tenant, conversa_id: int) -> Conversa:
    conversa = session.get(Conversa, conversa_id)
    if conversa is None or conversa.tenant_id != tenant.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversa não encontrada")
    return conversa


@router.post("/{tenant_slug}/{conversa_id}/devolver-bot", response_model=ConversaOut)
def devolver_bot(conversa_id: int, session: SessionDep, tenant: TenantDep) -> ConversaOut:
    conversa = _conversa_do_tenant(session, tenant, conversa_id)
    if conversa.status != StatusConversa.humano:
        raise HTTPException(status.HTTP_409_CONFLICT, "Conversa não está com humano")
    handoff.devolver_bot(conversa)
    session.commit()
    session.refresh(conversa)
    return _out(conversa, session.get(Cliente, conversa.cliente_id))
