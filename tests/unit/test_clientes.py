from app.models.tenant import Tenant
from app.services.clientes import obter_cliente


def test_obter_cliente_cria_na_primeira_vez(session, tenant):
    c = obter_cliente(session, tenant.id, "5511999990000", "Maria")
    assert c.id is not None
    assert c.telefone == "5511999990000" and c.nome == "Maria"
    assert c.tenant_id == tenant.id


def test_obter_cliente_repetido_reaproveita_a_linha(session, tenant):
    a = obter_cliente(session, tenant.id, "5511999990000", "Maria")
    b = obter_cliente(session, tenant.id, "5511999990000", None)
    assert a.id == b.id


def test_obter_cliente_preenche_nome_se_faltava(session, tenant):
    obter_cliente(session, tenant.id, "5511999990000", None)
    b = obter_cliente(session, tenant.id, "5511999990000", "Maria")
    assert b.nome == "Maria"


def test_clientes_sao_isolados_por_tenant(session, tenant):
    outro = Tenant(slug="outro-cliente", nome="Outro negócio")
    session.add(outro)
    session.commit()

    a = obter_cliente(session, tenant.id, "5511999990000", "Maria")
    b = obter_cliente(session, outro.id, "5511999990000", "João")

    assert a.id != b.id
    assert a.nome == "Maria" and b.nome == "João"
