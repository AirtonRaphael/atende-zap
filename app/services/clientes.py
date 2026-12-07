"""Cadastro de clientes."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Cliente


def obter_cliente(session: Session, tenant_id: int, telefone: str, nome: str | None) -> Cliente:
    cliente = session.scalar(
        select(Cliente).where(Cliente.tenant_id == tenant_id, Cliente.telefone == telefone)
    )
    if cliente is None:
        cliente = Cliente(tenant_id=tenant_id, telefone=telefone, nome=nome)
        session.add(cliente)
        session.flush()
    elif nome and not cliente.nome:
        cliente.nome = nome
    return cliente
