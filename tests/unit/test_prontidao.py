import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.services import configuracao, fatos, prontidao, servicos
from app.services.configuracao import Alteracao


@pytest.fixture(autouse=True)
def _config_chave(monkeypatch):
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())


def test_sem_nada_cadastrado_lista_os_tres_avisos(session, tenant):
    avisos = prontidao.avisos(session, tenant.id)
    textos = [a.texto for a in avisos]
    assert len(avisos) == 3
    assert any("IA" in t for t in textos)
    assert any("serviço" in t for t in textos)
    assert any("Endereço" in t for t in textos)


def test_ia_configurada_remove_o_aviso_de_ia(session, tenant):
    configuracao.atualizar(
        session, tenant.id, Alteracao(llm_provedor="anthropic", llm_modelo="claude", llm_chave="sk-1")
    )
    session.commit()
    textos = [a.texto for a in prontidao.avisos(session, tenant.id)]
    assert not any("IA" in t for t in textos)


def test_servico_ativo_remove_o_aviso_de_servico(session, tenant):
    servicos.salvar_lista(session, tenant.id, [{"nome": "Corte", "ativo": True, "duracao_min": 30}])
    session.commit()
    textos = [a.texto for a in prontidao.avisos(session, tenant.id)]
    assert not any("serviço" in t for t in textos)


def test_endereco_preenchido_remove_o_aviso_de_endereco(session, tenant):
    fatos.salvar(session, tenant.id, {"endereco": "Rua Um, 123"})
    session.commit()
    textos = [a.texto for a in prontidao.avisos(session, tenant.id)]
    assert not any("Endereço" in t for t in textos)


def test_tudo_cadastrado_lista_vazia(session, tenant):
    configuracao.atualizar(
        session, tenant.id, Alteracao(llm_provedor="anthropic", llm_modelo="claude", llm_chave="sk-1")
    )
    servicos.salvar_lista(session, tenant.id, [{"nome": "Corte", "ativo": True, "duracao_min": 30}])
    fatos.salvar(session, tenant.id, {"endereco": "Rua Um, 123"})
    session.commit()
    assert prontidao.avisos(session, tenant.id) == []
