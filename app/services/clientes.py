"""Cadastro de clientes."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Cliente


def obter_cliente(session: Session, telefone: str, nome: str | None) -> Cliente:
    cliente = session.scalar(select(Cliente).where(Cliente.telefone == telefone))
    if cliente is None:
        cliente = Cliente(telefone=telefone, nome=nome)
        session.add(cliente)
        session.flush()
    elif nome and not cliente.nome:
        cliente.nome = nome
    return cliente
