import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.core.cripto import ChaveAusente, SegredoIlegivel
from app.services.configuracao import (
    Alteracao,
    ChaveDoNovoProvedor,
    app_secret,
    atualizar,
    llm_chave,
    mascarar,
    obter,
    token,
)

CHAVE = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
def chave(monkeypatch):
    monkeypatch.setattr(settings, "config_chave", CHAVE)


def test_obter_cria_linha_unica_com_verify_token(session, tenant):
    a = obter(session, tenant.id)
    b = obter(session, tenant.id)
    assert a.id == b.id == 1
    assert len(a.whatsapp_verify_token) >= 20


def test_segredos_ficam_cifrados_no_banco(session, tenant):
    atualizar(session, tenant.id, Alteracao(whatsapp_token="EAAsegredo123", whatsapp_app_secret="abc"))
    cfg = obter(session, tenant.id)
    assert "EAAsegredo123" not in cfg.whatsapp_token_cifrado
    assert token(cfg) == "EAAsegredo123" and app_secret(cfg) == "abc"
    assert mascarar(cfg.whatsapp_token_cifrado) == "…o123"


def test_salvar_sem_segredos_mantem_os_atuais(session, tenant):
    atualizar(session, tenant.id, Alteracao(whatsapp_token="EAA1"))
    atualizar(session, tenant.id, Alteracao(negocio_nome="Loja X", whatsapp_token=""))
    assert token(obter(session, tenant.id)) == "EAA1"
    assert obter(session, tenant.id).negocio_nome == "Loja X"


def test_salvar_sem_config_chave_mostra_erro(session, tenant, monkeypatch):
    monkeypatch.setattr(settings, "config_chave", "")
    with pytest.raises(ChaveAusente):
        atualizar(session, tenant.id, Alteracao(whatsapp_token="EAA1"))


def test_chave_trocada(session, tenant, monkeypatch):
    atualizar(session, tenant.id, Alteracao(whatsapp_token="EAA1"))
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    cfg = obter(session, tenant.id)
    assert mascarar(cfg.whatsapp_token_cifrado) == "ilegível"
    with pytest.raises(SegredoIlegivel):
        token(cfg)


def test_salvar_sem_chave_desfaz_campos_nao_secretos(session, tenant, monkeypatch):
    atualizar(session, tenant.id, Alteracao(negocio_nome="Antigo"))
    monkeypatch.setattr(settings, "config_chave", "")
    with pytest.raises(ChaveAusente):
        atualizar(session, tenant.id, Alteracao(negocio_nome="Novo", whatsapp_token="EAA1"))
    session.expire_all()
    assert obter(session, tenant.id).negocio_nome == "Antigo"
    assert not session.dirty


def test_mascarar_sem_chave_vira_ilegivel(session, tenant, monkeypatch):
    atualizar(session, tenant.id, Alteracao(whatsapp_token="EAA1"))
    cifrado = obter(session, tenant.id).whatsapp_token_cifrado
    monkeypatch.setattr(settings, "config_chave", "")
    assert mascarar(cifrado) == "ilegível"


def test_obter_corrida_na_criacao_relê_a_linha(session, tenant, monkeypatch):
    from sqlalchemy.exc import IntegrityError

    from app.models.configuracao import Configuracao

    # outra sessão "ganha" a corrida: a linha existe, mas o scalar() inicial não a viu
    outra = Configuracao(tenant_id=tenant.id, negocio_nome="Outra", whatsapp_verify_token="vt")
    chamadas = {"n": 0}
    real_scalar = session.scalar

    def scalar_falso(*a, **kw):
        chamadas["n"] += 1
        return None if chamadas["n"] == 1 else real_scalar(*a, **kw)

    real_commit = session.commit

    def commit_falso():
        session.rollback()
        session.add(outra)
        real_commit()  # grava a "outra" e simula o conflito para a nossa
        raise IntegrityError("insert", {}, Exception("duplicada"))

    monkeypatch.setattr(session, "scalar", scalar_falso)
    monkeypatch.setattr(session, "commit", commit_falso)
    cfg = obter(session, tenant.id)
    assert cfg.negocio_nome == "Outra"


def test_ia_do_assinante_chave_cifrada_e_mascarada(session, tenant):
    atualizar(
        session, tenant.id,
        Alteracao(
            llm_provedor=" anthropic ", llm_modelo=" claude-haiku-5-5 ", llm_chave="sk-ant-abcd1234"
        ),
    )
    cfg = obter(session, tenant.id)
    assert cfg.llm_provedor == "anthropic" and cfg.llm_modelo == "claude-haiku-5-5"
    assert "sk-ant-abcd1234" not in cfg.llm_chave_cifrada
    assert llm_chave(cfg) == "sk-ant-abcd1234"
    assert mascarar(cfg.llm_chave_cifrada) == "…1234"


def test_salvar_ia_sem_chave_mantem_a_atual(session, tenant):
    atualizar(session, tenant.id, Alteracao(llm_provedor="openai", llm_modelo="m", llm_chave="sk-1111"))
    atualizar(session, tenant.id, Alteracao(llm_modelo="m2", llm_chave=""))
    atualizar(session, tenant.id, Alteracao(llm_chave=None))
    cfg = obter(session, tenant.id)
    assert llm_chave(cfg) == "sk-1111" and cfg.llm_modelo == "m2"


def test_llm_chave_vazia_sem_chave_cadastrada(session, tenant):
    assert llm_chave(obter(session, tenant.id)) == ""


def test_trocar_provedor_sem_nova_chave_e_recusado(session, tenant):
    atualizar(session, tenant.id, Alteracao(llm_provedor="openai", llm_modelo="gpt-x", llm_chave="sk-openai"))
    session.commit()
    for vazia in (None, "", "   "):
        with pytest.raises(ChaveDoNovoProvedor, match="Informe a chave de API do novo provedor."):
            atualizar(
                session, tenant.id,
                Alteracao(negocio_nome="Outro", llm_provedor="anthropic",
                          llm_modelo="claude-haiku-5-5", llm_chave=vazia),
            )
        session.expire_all()
        cfg = obter(session, tenant.id)
        assert (cfg.llm_provedor, cfg.llm_modelo) == ("openai", "gpt-x")
        assert cfg.negocio_nome != "Outro" and llm_chave(cfg) == "sk-openai"


def test_trocar_provedor_com_nova_chave_passa(session, tenant):
    atualizar(session, tenant.id, Alteracao(llm_provedor="openai", llm_modelo="gpt-x", llm_chave="sk-openai"))
    atualizar(session, tenant.id, Alteracao(llm_provedor="anthropic", llm_modelo="claude-haiku-5-5",
                                 llm_chave="sk-ant"))
    cfg = obter(session, tenant.id)
    assert cfg.llm_provedor == "anthropic" and llm_chave(cfg) == "sk-ant"


def test_configuracao_e_isolada_por_tenant(session, tenant):
    from app.models.tenant import Tenant

    outro = Tenant(slug="outro", nome="Outro negócio")
    session.add(outro)
    session.commit()
    atualizar(session, tenant.id, Alteracao(negocio_nome="Negócio A"))
    atualizar(session, outro.id, Alteracao(negocio_nome="Negócio B"))
    assert obter(session, tenant.id).negocio_nome == "Negócio A"
    assert obter(session, outro.id).negocio_nome == "Negócio B"


def test_mesmo_provedor_ou_sem_chave_guardada_nao_exige_chave(session, tenant):
    atualizar(session, tenant.id, Alteracao(llm_provedor="groq", llm_modelo="m"))  # nada a vazar
    atualizar(session, tenant.id, Alteracao(llm_provedor="openai", llm_modelo="m", llm_chave="sk-1"))
    atualizar(session, tenant.id, Alteracao(llm_provedor=" openai ", llm_modelo="m2", llm_chave=""))
    assert obter(session, tenant.id).llm_modelo == "m2"
