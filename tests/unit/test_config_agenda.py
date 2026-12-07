import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_padroes_da_agenda():
    assert Settings.model_fields["agenda_passo_min"].default == 30
    assert Settings.model_fields["agenda_duracao_min"].default == 60


@pytest.mark.parametrize("passo", ["0", "-30", "4", "481"])
def test_passo_invalido_falha_na_partida(passo, monkeypatch):
    monkeypatch.setenv("AGENDA_PASSO_MIN", passo)
    with pytest.raises(ValidationError, match="AGENDA_PASSO_MIN"):
        Settings(_env_file=None)


@pytest.mark.parametrize("duracao", ["0", "-1", "14", "481"])
def test_duracao_padrao_invalida_falha_na_partida(duracao, monkeypatch):
    monkeypatch.setenv("AGENDA_DURACAO_MIN", duracao)
    with pytest.raises(ValidationError, match="AGENDA_DURACAO_MIN"):
        Settings(_env_file=None)


def test_valores_validos(monkeypatch):
    monkeypatch.setenv("AGENDA_PASSO_MIN", "15")
    monkeypatch.setenv("AGENDA_DURACAO_MIN", "45")
    s = Settings(_env_file=None)
    assert (s.agenda_passo_min, s.agenda_duracao_min) == (15, 45)


def test_limites_aceitos(monkeypatch):
    monkeypatch.setenv("AGENDA_PASSO_MIN", "5")
    monkeypatch.setenv("AGENDA_DURACAO_MIN", "15")
    s = Settings(_env_file=None)
    assert (s.agenda_passo_min, s.agenda_duracao_min) == (5, 15)
    monkeypatch.setenv("AGENDA_PASSO_MIN", "480")
    monkeypatch.setenv("AGENDA_DURACAO_MIN", "480")
    s = Settings(_env_file=None)
    assert (s.agenda_passo_min, s.agenda_duracao_min) == (480, 480)


def test_mensagem_cita_a_variavel_e_a_faixa(monkeypatch):
    monkeypatch.setenv("AGENDA_PASSO_MIN", "4")
    with pytest.raises(ValidationError) as e:
        Settings(_env_file=None)
    assert "AGENDA_PASSO_MIN deve ficar entre 5 e 480 minutos" in str(e.value)


@pytest.mark.parametrize("valor", ["4", "31", "0", "45"])
def test_llm_timeout_fora_da_faixa_e_recusado_com_o_nome_da_variavel(monkeypatch, valor):
    monkeypatch.setenv("LLM_TIMEOUT", valor)
    with pytest.raises(ValidationError, match="LLM_TIMEOUT"):
        Settings(_env_file=None)


def test_llm_timeout_padrao_e_limites_validos(monkeypatch):
    monkeypatch.delenv("LLM_TIMEOUT", raising=False)
    assert Settings(_env_file=None).llm_timeout == 20.0
    for valor in ("5", "30"):
        monkeypatch.setenv("LLM_TIMEOUT", valor)
        assert Settings(_env_file=None).llm_timeout == float(valor)
