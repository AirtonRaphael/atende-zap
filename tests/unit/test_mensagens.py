import pytest
from sqlalchemy import func, select

from app.llm import FakeLLM, LLMError
from app.models import Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.models.mensagem import Origem
from app.schemas.mensagem import MensagemEntrada
from app.seed import seed_faq
from app.services import conversa
from app.services.conversa import RESPOSTA_ERRO_LLM, RESPOSTA_SEM_FAQ

TEL = "5511999990000"


def _payload(wa_id="wamid.1", texto="que horas abre?", **kw):
    return {"telefone": TEL, "texto": texto, "wa_message_id": wa_id, **kw}


@pytest.fixture()
def com_faq(session):
    seed_faq(session)


def _contar(session, modelo):
    return session.scalar(select(func.count()).select_from(modelo))


def test_responde_com_llm_e_persiste(client, session, com_faq, fake_llm):
    r = client.post("/mensagens", json=_payload(nome="Ana"))
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["acao"] == "responder"
    assert corpo["texto"] == "Abrimos às 18h."
    assert corpo["telefone"] == TEL

    origens = list(session.scalars(select(Mensagem.origem).order_by(Mensagem.id)))
    assert origens == [Origem.cliente, Origem.bot]
    # prompt levou o FAQ de horário
    assert "horário de funcionamento" in fake_llm.chamadas[0][0]["content"]


def test_webhook_repetido_e_ignorado(client, session, com_faq, fake_llm):
    client.post("/mensagens", json=_payload())
    r = client.post("/mensagens", json=_payload())
    assert r.json()["acao"] == "ignorar"
    assert len(fake_llm.chamadas) == 1
    assert _contar(session, Mensagem) == 2  # entrada + resposta, sem duplicar


def test_mesma_conversa_para_mesmo_cliente(client, session, com_faq):
    a = client.post("/mensagens", json=_payload("wamid.1")).json()
    b = client.post("/mensagens", json=_payload("wamid.2", "aceita pix?")).json()
    assert a["conversa_id"] == b["conversa_id"]
    assert _contar(session, Conversa) == 1


def test_sem_faq_nao_chama_llm(client, com_faq, fake_llm):
    r = client.post("/mensagens", json=_payload(texto="qual a capital da França?"))
    assert r.json()["texto"] == RESPOSTA_SEM_FAQ
    assert fake_llm.chamadas == []


def test_llm_responde_nao_sei(client, com_faq, fake_llm):
    fake_llm.padrao = "NAO_SEI"
    assert client.post("/mensagens", json=_payload()).json()["texto"] == RESPOSTA_SEM_FAQ


def test_llm_falha(client, com_faq, fake_llm):
    fake_llm._fila.append(LLMError("off"))
    r = client.post("/mensagens", json=_payload())
    assert r.json()["acao"] == "responder"
    assert r.json()["texto"] == RESPOSTA_ERRO_LLM


def test_conversa_com_humano_nao_responde(client, session, com_faq, fake_llm):
    conv_id = client.post("/mensagens", json=_payload("wamid.1")).json()["conversa_id"]
    session.get(Conversa, conv_id).status = StatusConversa.humano
    session.commit()

    r = client.post("/mensagens", json=_payload("wamid.2", "oi?"))
    assert r.json() == {
        "acao": "aguardar_humano", "telefone": TEL, "conversa_id": conv_id, "texto": None,
    }
    assert len(fake_llm.chamadas) == 1
    assert _contar(session, Mensagem) == 3  # mensagem do cliente fica salva para o humano


def test_conversa_fechada_abre_nova(client, session, com_faq):
    conv_id = client.post("/mensagens", json=_payload("wamid.1")).json()["conversa_id"]
    session.get(Conversa, conv_id).status = StatusConversa.fechada
    session.commit()
    novo = client.post("/mensagens", json=_payload("wamid.2")).json()["conversa_id"]
    assert novo != conv_id


@pytest.mark.parametrize(
    "ajuste",
    [{"telefone": "123"}, {"telefone": "+5511999990000"}, {"texto": ""}, {"wa_message_id": ""}],
)
def test_validacao(client, ajuste):
    assert client.post("/mensagens", json={**_payload(), **ajuste}).status_code == 422


def test_corrida_no_unique_vira_ignorar(session, com_faq, monkeypatch):
    # simula outro worker gravando o mesmo wa_message_id entre a checagem e o flush
    monkeypatch.setattr(conversa, "ja_processada", lambda s, w: False)
    entrada = MensagemEntrada(**_payload())
    llm = FakeLLM()
    assert conversa.processar(session, llm, entrada).acao == "responder"
    assert conversa.processar(session, llm, entrada).acao == "ignorar"


def test_nome_preenchido_depois(session, com_faq):
    llm = FakeLLM()
    conversa.processar(session, llm, MensagemEntrada(**_payload("w1")))
    conversa.processar(session, llm, MensagemEntrada(**_payload("w2", nome="Ana")))
    cliente = conversa.obter_cliente(session, TEL, None)
    assert cliente.nome == "Ana"
