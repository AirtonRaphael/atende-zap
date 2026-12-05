from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.models import Cliente, Conversa
from app.models.conversa import StatusConversa
from app.schemas.conversa import ConversaOut
from app.services import handoff

router = APIRouter(prefix="/conversas", tags=["conversas"])
SessionDep = Annotated[Session, Depends(get_session)]


def _out(conversa: Conversa, cliente: Cliente) -> ConversaOut:
    return ConversaOut(
        id=conversa.id,
        cliente_id=cliente.id,
        telefone=cliente.telefone,
        nome=cliente.nome,
        status=conversa.status,
        atualizada_em=conversa.atualizada_em,
    )


@router.get("", response_model=list[ConversaOut])
def listar(session: SessionDep, status: StatusConversa | None = None) -> list[ConversaOut]:
    """Mais recentes primeiro. `?status=humano` = fila do atendente."""
    stmt = (
        select(Conversa, Cliente)
        .join(Cliente, Cliente.id == Conversa.cliente_id)
        .order_by(Conversa.atualizada_em.desc(), Conversa.id.desc())
    )
    if status is not None:
        stmt = stmt.where(Conversa.status == status)
    return [_out(c, cli) for c, cli in session.execute(stmt)]


@router.post("/{conversa_id}/devolver-bot", response_model=ConversaOut)
def devolver_bot(conversa_id: int, session: SessionDep) -> ConversaOut:
    conversa = session.get(Conversa, conversa_id)
    if conversa is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversa não encontrada")
    if conversa.status != StatusConversa.humano:
        raise HTTPException(status.HTTP_409_CONFLICT, "Conversa não está com humano")
    handoff.devolver_bot(conversa)
    session.commit()
    session.refresh(conversa)
    return _out(conversa, session.get(Cliente, conversa.cliente_id))
