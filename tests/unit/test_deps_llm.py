import pytest
from cryptography.fernet import Fernet

from app.api.deps import get_llm
from app.core.config import settings
from app.llm import AnthropicLLM, IaNaoConfiguradaError, OpenAICompativelLLM
from app.llm.base import Provedor
from app.llm.indisponivel import IaNaoConfigurada
from app.services.configuracao import Alteracao, atualizar


@pytest.fixture(autouse=True)
def chave(monkeypatch):
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())


def test_sem_configuracao_devolve_ia_nao_configurada(session):
    llm = get_llm(session)
    assert isinstance(llm, IaNaoConfigurada)
    with pytest.raises(IaNaoConfiguradaError, match="IA não configurada"):
        llm.responder([])
    with pytest.raises(IaNaoConfiguradaError, match="IA não configurada"):
        llm.conversar([], [])


def test_sem_chave_ou_modelo_devolve_ia_nao_configurada(session):
    atualizar(session, Alteracao(llm_provedor="openai", llm_modelo="m"))
    assert isinstance(get_llm(session), IaNaoConfigurada)


def test_anthropic_devolve_anthropic_llm(session):
    atualizar(session, Alteracao(llm_provedor="anthropic", llm_modelo="claude-haiku-5-5",
                                 llm_chave="sk-ant-x"))
    llm = get_llm(session)
    assert isinstance(llm, AnthropicLLM) and llm.modelo == "claude-haiku-5-5"


def test_openai_monta_adapter_compativel_e_reflete_troca_de_chave(session):
    atualizar(session, Alteracao(llm_provedor=Provedor.openai, llm_modelo="gpt-x", llm_chave="k1"))
    a = get_llm(session)
    assert isinstance(a, OpenAICompativelLLM) and a.nome == "openai"
    atualizar(session, Alteracao(llm_chave="k2"))
    b = get_llm(session)
    assert b is not a and b._client.headers["Authorization"] == "Bearer k2"


def test_provedor_invalido_ou_chave_ilegivel_nao_quebra(session, monkeypatch):
    atualizar(session, Alteracao(llm_provedor="openai", llm_modelo="m", llm_chave="k"))
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    assert isinstance(get_llm(session), IaNaoConfigurada)
    from app.services.configuracao import obter

    cfg = obter(session)
    cfg.llm_provedor = "xyz"
    session.commit()
    assert isinstance(get_llm(session), IaNaoConfigurada)
