import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_padroes_da_agenda():
    assert Settings.model_fields["agenda_passo_min"].default == 30
    assert Settings.model_fields["agenda_duracao_min"].default == 60


@pytest.mark.parametrize("passo", ["0", "-30", "4"])
def test_passo_invalido_falha_na_partida(passo, monkeypatch):
    monkeypatch.setenv("AGENDA_PASSO_MIN", passo)
    with pytest.raises(ValidationError, match="agenda_passo_min"):
        Settings(_env_file=None)


@pytest.mark.parametrize("duracao", ["0", "-1", "14"])
def test_duracao_padrao_invalida_falha_na_partida(duracao, monkeypatch):
    monkeypatch.setenv("AGENDA_DURACAO_MIN", duracao)
    with pytest.raises(ValidationError, match="agenda_duracao_min"):
        Settings(_env_file=None)


def test_valores_validos(monkeypatch):
    monkeypatch.setenv("AGENDA_PASSO_MIN", "15")
    monkeypatch.setenv("AGENDA_DURACAO_MIN", "45")
    s = Settings(_env_file=None)
    assert (s.agenda_passo_min, s.agenda_duracao_min) == (15, 45)
