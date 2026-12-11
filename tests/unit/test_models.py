import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Cliente, Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.models.mensagem import Direcao, Origem


def _msg(tenant_id: int, conversa_id: int, wa_id: str) -> Mensagem:
    return Mensagem(
        tenant_id=tenant_id, conversa_id=conversa_id, direcao=Direcao.entrada,
        origem=Origem.cliente, texto="oi", wa_message_id=wa_id,
    )


def test_conversa_default_bot(session, tenant):
    c = Cliente(tenant_id=tenant.id, telefone="5511999990000")
    session.add(c)
    session.flush()
    conv = Conversa(tenant_id=tenant.id, cliente_id=c.id)
    session.add(conv)
    session.flush()
    assert conv.status == StatusConversa.bot


def test_wa_message_id_unico(session, tenant):
    c = Cliente(tenant_id=tenant.id, telefone="5511999990000")
    session.add(c)
    session.flush()
    conv = Conversa(tenant_id=tenant.id, cliente_id=c.id)
    session.add(conv)
    session.flush()
    session.add(_msg(tenant.id, conv.id, "wamid.1"))
    session.flush()
    session.add(_msg(tenant.id, conv.id, "wamid.1"))
    with pytest.raises(IntegrityError):
        session.flush()
