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
        "me passa para uma pessoa",
        "quero falar com um atendente?",
        "pode me passar para um atendente?",
        "oi, quero falar com um atendente",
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
        "você é humano?",  # pergunta de identidade vai para o agente, não é pedido
        "tô falando com um atendente?",
        "estou falando com uma pessoa?",
        "é uma pessoa de verdade?",
        "Vc é um robô?",
        "oi, você é humano?",
        "olá, tô falando com um atendente?",
        "Oi! Bom dia, vc é um robô?",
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
    handoff.transferir(c, handoff.MotivoTransferencia.falhas_seguidas)
    assert (c.status, c.falhas_seguidas) == (StatusConversa.humano, 0)
    c.falhas_seguidas = 1
    handoff.devolver_bot(c)
    assert (c.status, c.falhas_seguidas) == (StatusConversa.bot, 0)


def test_textos_neutros():
    from app.services.agente import RESPOSTA_ERRO_LLM

    assert handoff.TEXTO_TRANSFERENCIA == "Só um instante, já te respondo."
    assert handoff.TEXTO_TRANSFERENCIA_PEDIDO == "Claro! Só um instante, já te respondo."
    assert RESPOSTA_ERRO_LLM == "Desculpa, não consegui ver isso agora. Pode me mandar de novo?"
    for t in (handoff.TEXTO_TRANSFERENCIA, handoff.TEXTO_TRANSFERENCIA_PEDIDO, RESPOSTA_ERRO_LLM):
        assert "atendente" not in t.lower() and "robô" not in t.lower()
    assert not hasattr(handoff, "TEXTO_TRANSFERENCIA_FALHAS")


def test_transferir_grava_motivo_e_loga_sem_texto_do_cliente(caplog):
    c = Conversa(status=StatusConversa.bot, id=42)
    with caplog.at_level("INFO"):
        handoff.transferir(c, handoff.MotivoTransferencia.sem_fundamento)
    assert c.transferida_motivo == "sem_fundamento"
    [registro] = [r for r in caplog.records if "transferida motivo" in r.message]
    assert "sem_fundamento" in registro.message
    assert "quero cancelar" not in registro.message  # nenhum texto do cliente no log


def test_devolver_bot_limpa_motivo():
    c = Conversa(status=StatusConversa.humano, transferida_motivo="pedido_cliente")
    handoff.devolver_bot(c)
    assert c.transferida_motivo is None


@pytest.mark.parametrize("motivo", list(handoff.MotivoTransferencia))
def test_rotulo_motivo_cobre_todo_motivo(motivo):
    assert handoff.rotulo_motivo(motivo.value)


def test_rotulo_motivo_none_ou_desconhecido():
    assert handoff.rotulo_motivo(None) is None
    assert handoff.rotulo_motivo("lixo") is None
