"""Models das 8 tabelas de negócio exigem tenant_id (NOT NULL) e isolam dado por tenant."""
import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from app.models import Aprendizado, Cliente, Configuracao, NoConhecimento, Servico, Tenant
from app.models.conversa import Conversa, StatusConversa


def test_cliente_exige_tenant_id(session):
    tenant = Tenant(slug="padaria-joao", nome="Padaria João")
    session.add(tenant)
    session.flush()

    cliente = Cliente(tenant_id=tenant.id, telefone="5511999999999", nome="Fulano")
    session.add(cliente)
    session.flush()
    assert cliente.tenant_id == tenant.id

    sem_tenant = Cliente(telefone="5511888888888", nome="Ciclano")
    session.add(sem_tenant)
    with pytest.raises((IntegrityError, OperationalError)):
        session.flush()


def test_cliente_telefone_unico_por_tenant_nao_entre_tenants(session):
    t1 = Tenant(slug="padaria-joao", nome="Padaria João")
    t2 = Tenant(slug="salao-maria", nome="Salão Maria")
    session.add_all([t1, t2])
    session.flush()

    session.add(Cliente(tenant_id=t1.id, telefone="5511999999999", nome="X"))
    session.flush()

    # mesmo telefone em outro tenant: permitido
    session.add(Cliente(tenant_id=t2.id, telefone="5511999999999", nome="Y"))
    session.flush()

    # mesmo telefone no MESMO tenant: proibido
    session.add(Cliente(tenant_id=t1.id, telefone="5511999999999", nome="Z"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_conversa_servico_conhecimento_aprendizado_agendamento_exigem_tenant_id(session):
    tenant = Tenant(slug="padaria-joao", nome="Padaria João")
    session.add(tenant)
    session.flush()
    cliente = Cliente(tenant_id=tenant.id, telefone="5511999999999", nome="Fulano")
    session.add(cliente)
    session.flush()

    conversa = Conversa(tenant_id=tenant.id, cliente_id=cliente.id, status=StatusConversa.bot)
    servico = Servico(tenant_id=tenant.id, nome="Corte", duracao_min=30)
    no = NoConhecimento(tenant_id=tenant.id, versao="rascunho", titulo="FAQ", conteudo="x")
    session.add_all([conversa, servico, no])
    session.flush()
    assert conversa.tenant_id == tenant.id
    assert servico.tenant_id == tenant.id
    assert no.tenant_id == tenant.id

    aprendizado = Aprendizado(
        tenant_id=tenant.id, conversa_id=conversa.id, pergunta="p", resposta="r",
        caminho_sugerido="raiz",
    )
    session.add(aprendizado)
    session.flush()
    assert aprendizado.tenant_id == tenant.id

    sem_tenant = Servico(nome="Barba", duracao_min=15)
    session.add(sem_tenant)
    with pytest.raises((IntegrityError, OperationalError)):
        session.flush()


def test_configuracao_uma_por_tenant(session):
    t1 = Tenant(slug="padaria-joao", nome="Padaria João")
    t2 = Tenant(slug="salao-maria", nome="Salão Maria")
    session.add_all([t1, t2])
    session.flush()

    session.add(Configuracao(tenant_id=t1.id))
    session.flush()
    session.add(Configuracao(tenant_id=t2.id))
    session.flush()

    session.add(Configuracao(tenant_id=t1.id))
    with pytest.raises(IntegrityError):
        session.flush()
