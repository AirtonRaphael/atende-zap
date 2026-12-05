import pytest

from app.models import Conversa
from app.models.conversa import StatusConversa
from app.services import handoff


@pytest.mark.parametrize(
    "texto",
    [
        "atendente",
        "Quero falar com um ATENDENTE por favor",
        "humano",
        "chama o gerente",
        "quero falar com alguém",
        "posso conversar com uma pessoa?",
        "tem pessoa de verdade aí?",
        "não quero falar com robô",
    ],
)
def test_pediu_humano(texto):
    assert handoff.pediu_humano(texto)


@pytest.mark.parametrize(
    "texto",
    [
        "que horas abre?",
        "reserva para 4 pessoas",
        "pizza de calabresa",
        "atende no domingo?",  # 'atende' não é 'atendente'
        "",
    ],
)
def test_nao_pediu_humano(texto):
    assert not handoff.pediu_humano(texto)


def test_duas_falhas_seguidas_atinge_limite():
    c = Conversa(falhas_seguidas=0)
    assert handoff.registrar_resultado(c, falhou=True) is False
    assert handoff.registrar_resultado(c, falhou=True) is True


def test_sucesso_zera_contador():
    c = Conversa(falhas_seguidas=1)
    assert handoff.registrar_resultado(c, falhou=False) is False
    assert c.falhas_seguidas == 0
    assert handoff.registrar_resultado(c, falhou=True) is False


def test_contador_none_tratado_como_zero():
    c = Conversa()
    assert handoff.registrar_resultado(c, falhou=True) is False
    assert c.falhas_seguidas == 1


def test_transferir_e_devolver():
    c = Conversa(status=StatusConversa.bot, falhas_seguidas=2)
    handoff.transferir(c)
    assert (c.status, c.falhas_seguidas) == (StatusConversa.humano, 0)
    c.falhas_seguidas = 1
    handoff.devolver_bot(c)
    assert (c.status, c.falhas_seguidas) == (StatusConversa.bot, 0)
