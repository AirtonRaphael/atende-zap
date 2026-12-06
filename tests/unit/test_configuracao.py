import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.core.cripto import ChaveAusente, SegredoIlegivel
from app.services.configuracao import (
    Alteracao,
    app_secret,
    atualizar,
    mascarar,
    obter,
    token,
)

CHAVE = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
def chave(monkeypatch):
    monkeypatch.setattr(settings, "config_chave", CHAVE)


def test_obter_cria_linha_unica_com_verify_token(session):
    a = obter(session)
    b = obter(session)
    assert a.id == b.id == 1
    assert len(a.whatsapp_verify_token) >= 20


def test_segredos_ficam_cifrados_no_banco(session):
    atualizar(session, Alteracao(whatsapp_token="EAAsegredo123", whatsapp_app_secret="abc"))
    cfg = obter(session)
    assert "EAAsegredo123" not in cfg.whatsapp_token_cifrado
    assert token(cfg) == "EAAsegredo123" and app_secret(cfg) == "abc"
    assert mascarar(cfg.whatsapp_token_cifrado) == "…o123"


def test_salvar_sem_segredos_mantem_os_atuais(session):
    atualizar(session, Alteracao(whatsapp_token="EAA1"))
    atualizar(session, Alteracao(negocio_nome="Loja X", whatsapp_token=""))
    assert token(obter(session)) == "EAA1"
    assert obter(session).negocio_nome == "Loja X"


def test_salvar_sem_config_chave_mostra_erro(session, monkeypatch):
    monkeypatch.setattr(settings, "config_chave", "")
    with pytest.raises(ChaveAusente):
        atualizar(session, Alteracao(whatsapp_token="EAA1"))


def test_chave_trocada(session, monkeypatch):
    atualizar(session, Alteracao(whatsapp_token="EAA1"))
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    cfg = obter(session)
    assert mascarar(cfg.whatsapp_token_cifrado) == "ilegível"
    with pytest.raises(SegredoIlegivel):
        token(cfg)


def test_salvar_sem_chave_desfaz_campos_nao_secretos(session, monkeypatch):
    atualizar(session, Alteracao(negocio_nome="Antigo"))
    monkeypatch.setattr(settings, "config_chave", "")
    with pytest.raises(ChaveAusente):
        atualizar(session, Alteracao(negocio_nome="Novo", whatsapp_token="EAA1"))
    session.expire_all()
    assert obter(session).negocio_nome == "Antigo"
    assert not session.dirty


def test_mascarar_sem_chave_vira_ilegivel(session, monkeypatch):
    atualizar(session, Alteracao(whatsapp_token="EAA1"))
    cifrado = obter(session).whatsapp_token_cifrado
    monkeypatch.setattr(settings, "config_chave", "")
    assert mascarar(cifrado) == "ilegível"
