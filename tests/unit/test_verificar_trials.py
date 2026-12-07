from datetime import timedelta

from app.core.config import settings
from app.models.tenant import StatusTenant, Tenant
from app.scripts.verificar_trials import executar


def _criar_tenant(session, slug, dias_desde_criacao):
    t = Tenant(slug=slug, nome=f"Negócio {slug}")
    session.add(t)
    session.flush()
    t.criado_em = t.criado_em - timedelta(days=dias_desde_criacao)
    session.commit()
    return t


def test_suspende_trial_vencido(session):
    vencido = _criar_tenant(session, "vencido", settings.trial_dias + 1)

    resultado = executar(session)
    session.commit()

    assert vencido in resultado["suspensos"]
    assert resultado["vencendo"] == []
    session.refresh(vencido)
    assert vencido.status == StatusTenant.suspenso


def test_lista_trial_vencendo_em_1_dia_sem_suspender(session):
    vencendo = _criar_tenant(session, "vencendo", settings.trial_dias - 1)

    resultado = executar(session)
    session.commit()

    assert vencendo in resultado["vencendo"]
    assert resultado["suspensos"] == []
    session.refresh(vencendo)
    assert vencendo.status == StatusTenant.trial


def test_ignora_trial_longe_do_fim(session):
    _criar_tenant(session, "recente", 1)

    resultado = executar(session)

    assert resultado["suspensos"] == []
    assert resultado["vencendo"] == []


def test_ignora_tenant_que_nao_esta_em_trial(session):
    ativo = _criar_tenant(session, "ja-ativo", settings.trial_dias + 1)
    ativo.status = StatusTenant.ativo
    session.commit()

    resultado = executar(session)

    assert resultado["suspensos"] == []
    assert resultado["vencendo"] == []
