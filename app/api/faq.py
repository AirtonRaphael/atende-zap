from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.models import Faq
from app.schemas.faq import FaqCreate, FaqOut, FaqUpdate

router = APIRouter(prefix="/faq", tags=["faq"])
SessionDep = Annotated[Session, Depends(get_session)]


def _get_or_404(session: Session, faq_id: int) -> Faq:
    faq = session.get(Faq, faq_id)
    if faq is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "FAQ não encontrado")
    return faq


@router.get("", response_model=list[FaqOut])
def listar(session: SessionDep, apenas_ativos: bool = False) -> list[Faq]:
    stmt = select(Faq).order_by(Faq.id)
    if apenas_ativos:
        stmt = stmt.where(Faq.ativo.is_(True))
    return list(session.scalars(stmt))


@router.get("/{faq_id}", response_model=FaqOut)
def obter(faq_id: int, session: SessionDep) -> Faq:
    return _get_or_404(session, faq_id)


@router.post("", response_model=FaqOut, status_code=status.HTTP_201_CREATED)
def criar(dados: FaqCreate, session: SessionDep) -> Faq:
    faq = Faq(**dados.model_dump())
    session.add(faq)
    session.commit()
    return faq


@router.patch("/{faq_id}", response_model=FaqOut)
def atualizar(faq_id: int, dados: FaqUpdate, session: SessionDep) -> Faq:
    faq = _get_or_404(session, faq_id)
    for campo, valor in dados.model_dump(exclude_unset=True).items():
        setattr(faq, campo, valor)
    session.commit()
    return faq


@router.delete("/{faq_id}", status_code=status.HTTP_204_NO_CONTENT)
def remover(faq_id: int, session: SessionDep) -> None:
    session.delete(_get_or_404(session, faq_id))
    session.commit()
