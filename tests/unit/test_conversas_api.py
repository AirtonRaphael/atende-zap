import pytest

from app.models import Conversa
from app.models.conversa import StatusConversa
from app.seed import seed_faq
from app.services.handoff import TEXTO_TRANSFERENCIA, TEXTO_TRANSFERENCIA_FALHAS

TEL = "5511999990000"


def _msg(client, wa_id, texto, telefone=TEL):
    return client.post(
        "/mensagens", json={"telefone": telefone, "texto": texto, "wa_message_id": wa_id}
    ).json()


@pytest.fixture(autouse=True)
def com_faq(session):
    seed_faq(session)


def test_palavra_chave_transfere_sem_chamar_llm(client, session, fake_llm):
    r = _msg(client, "w1", "quero um atendente")
    assert r["acao"] == "transferir"
    assert r["texto"] == TEXTO_TRANSFERENCIA
    assert fake_llm.chamadas == []
    assert session.get(Conversa, r["conversa_id"]).status == StatusConversa.humano


def test_depois_de_transferir_aguarda_humano(client):
    _msg(client, "w1", "humano")
    assert _msg(client, "w2", "oi?")["acao"] == "aguardar_humano"


def test_duas_falhas_seguidas_transferem(client):
    assert _msg(client, "w1", "qual a capital da França?")["acao"] == "responder"
    r = _msg(client, "w2", "e da Itália?")
    assert r["acao"] == "transferir"
    assert r["texto"] == TEXTO_TRANSFERENCIA_FALHAS


def test_falha_intercalada_com_acerto_nao_transfere(client):
    _msg(client, "w1", "qual a capital da França?")
    _msg(client, "w2", "que horas abre?")
    assert _msg(client, "w3", "e da Itália?")["acao"] == "responder"


def test_nao_sei_do_llm_conta_como_falha(client, fake_llm):
    fake_llm.padrao = "NAO_SEI"
    _msg(client, "w1", "que horas abre?")
    assert _msg(client, "w2", "aceita pix?")["acao"] == "transferir"


def test_listar_filtra_por_status_e_ordena(client):
    _msg(client, "w1", "que horas abre?", telefone="5511900000001")
    _msg(client, "w2", "atendente", telefone="5511900000002")
    todas = client.get("/conversas").json()
    assert len(todas) == 2
    humanas = client.get("/conversas", params={"status": "humano"}).json()
    assert [c["telefone"] for c in humanas] == ["5511900000002"]
    assert humanas[0]["status"] == "humano"
    assert client.get("/conversas", params={"status": "xyz"}).status_code == 422


def test_devolver_bot(client, fake_llm):
    conv_id = _msg(client, "w1", "atendente")["conversa_id"]
    r = client.post(f"/conversas/{conv_id}/devolver-bot")
    assert r.status_code == 200
    assert r.json()["status"] == "bot"
    assert _msg(client, "w2", "que horas abre?")["acao"] == "responder"


def test_devolver_bot_erros(client):
    assert client.post("/conversas/999/devolver-bot").status_code == 404
    conv_id = _msg(client, "w1", "que horas abre?")["conversa_id"]
    assert client.post(f"/conversas/{conv_id}/devolver-bot").status_code == 409
