from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integrations.calendario import FakeCalendar
from app.llm import (
    ChamadaFerramenta,
    Consumo,
    FakeLLM,
    IaNaoConfiguradaError,
    LLMError,
    RespostaLLM,
)
from app.models import Cliente, Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.models.mensagem import Direcao, Origem
from app.schemas.mensagem import MensagemEntrada
from app.services import conversa, servicos
from app.services.conversa import RESPOSTA_ERRO_LLM
from app.services.handoff import TEXTO_TRANSFERENCIA, TEXTO_TRANSFERENCIA_PEDIDO
from tests.unit.demo_conhecimento import publicar_demo
from tests.unit.recuperacao import FakeLLMRecuperador

import pytest

DUR = {"servico": "Limpeza de pele"}

TEL = "5511999990000"
URL = "/mensagens/teste"


def _payload(wa_id="wamid.1", texto="que horas abre?", **kw):
    return {"telefone": TEL, "texto": texto, "wa_message_id": wa_id, **kw}


@pytest.fixture()
def com_conhecimento(session, tenant):
    publicar_demo(session, tenant.id)


def _contar(session, modelo):
    return session.scalar(select(func.count()).select_from(modelo))


def test_responde_com_llm_e_persiste(client, session, tenant, com_conhecimento, fake_llm):
    r = client.post(URL, json=_payload(nome="Ana"))
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["acao"] == "responder"
    assert corpo["texto"] == "Abrimos às 18h."
    assert corpo["telefone"] == TEL

    origens = list(session.scalars(select(Mensagem.origem).order_by(Mensagem.id)))
    assert origens == [Origem.cliente, Origem.bot]
    # prompt levou o conhecimento publicado e a mensagem do cliente
    assert "Horário de funcionamento" in fake_llm.chamadas[0][0]["content"]
    assert fake_llm.chamadas[0][-1] == {"role": "user", "content": "que horas abre?"}


def test_webhook_repetido_e_ignorado(client, session, tenant, com_conhecimento, fake_llm):
    client.post(URL, json=_payload())
    r = client.post(URL, json=_payload())
    assert r.json()["acao"] == "ignorar"
    assert len(fake_llm.chamadas) == 1
    assert _contar(session, Mensagem) == 2  # entrada + resposta, sem duplicar


def test_mesma_conversa_para_mesmo_cliente(client, session, tenant, com_conhecimento):
    a = client.post(URL, json=_payload("wamid.1")).json()
    b = client.post(URL, json=_payload("wamid.2", "aceita pix?")).json()
    assert a["conversa_id"] == b["conversa_id"]
    assert _contar(session, Conversa) == 1


def test_ola_recebe_a_resposta_do_llm(client, tenant, com_conhecimento, fake_llm):
    fake_llm.padrao = "Olá! Bem-vindo, como posso ajudar?"
    r = client.post(URL, json=_payload(texto="olá"))
    assert r.json()["acao"] == "responder"
    assert r.json()["texto"] == "Olá! Bem-vindo, como posso ajudar?"
    assert len(fake_llm.chamadas) == 1


def test_pergunta_fora_das_informacoes_tambem_chama_llm(client, tenant, com_conhecimento, fake_llm):
    client.post(URL, json=_payload(texto="qual a capital da França?"))
    assert len(fake_llm.chamadas) == 1


def test_dois_erros_seguidos_transferem(client, session, tenant, com_conhecimento, fake_llm):
    fake_llm._fila.extend([LLMError("off"), LLMError("off")])
    a = client.post(URL, json=_payload("w1")).json()
    assert (a["acao"], a["texto"]) == ("responder", RESPOSTA_ERRO_LLM)
    b = client.post(URL, json=_payload("w2", "e aí?")).json()
    assert (b["acao"], b["texto"]) == ("transferir", TEXTO_TRANSFERENCIA)
    assert session.get(Conversa, b["conversa_id"]).status == StatusConversa.humano


def test_dois_erros_do_recuperador_seguidos_transferem(session, tenant, com_conhecimento):
    llm = FakeLLM([LLMError("off"), LLMError("off")])  # cada erro é do recuperador
    cal = FakeCalendar()
    a = conversa.processar(session, tenant.id, llm, cal, MensagemEntrada(**_payload("w1")))
    assert (a.acao, a.texto) == ("responder", RESPOSTA_ERRO_LLM)
    b = conversa.processar(session, tenant.id, llm, cal, MensagemEntrada(**_payload("w2", "e aí?")))
    assert (b.acao, b.texto) == ("transferir", TEXTO_TRANSFERENCIA)
    assert len(llm.chamadas) == 2  # o agente principal nunca rodou


def test_pergunta_sem_resposta_nos_dados_transfere_sem_chamar_o_principal(
    session, tenant, com_conhecimento
):
    from tests.unit.recuperacao import rec

    llm = FakeLLM([rec("informacao", suficiente=False)])
    entrada = MensagemEntrada(**_payload(texto="vocês têm vaga de emprego?"))
    r = conversa.processar(session, tenant.id, llm, FakeCalendar(), entrada)
    assert (r.acao, r.texto) == ("transferir", TEXTO_TRANSFERENCIA)
    assert len(llm.chamadas) == 1


def test_recuperador_decide_a_transferencia_de_ponta_a_ponta(client, session, tenant, fake_llm):
    from tests.unit.recuperacao import rec

    fake_llm.recuperacao = rec("saudacao", campos=["endereco"])  # modelo errou a intenção
    r = client.post(URL, json=_payload(texto="oi, qual o endereço?"))
    corpo = r.json()
    assert (corpo["acao"], corpo["texto"]) == ("transferir", TEXTO_TRANSFERENCIA)
    assert len(fake_llm.recuperacoes) == 1 and fake_llm.chamadas == []  # principal nunca rodou
    assert session.get(Conversa, corpo["conversa_id"]).status == StatusConversa.humano


def test_consumo_gravado_na_mensagem_do_bot(client, session, tenant, com_conhecimento, fake_llm):
    fake_llm._fila.append(
        RespostaLLM("Abrimos às 18h.", [], {"role": "assistant"}, Consumo(120, 30, 800))
    )
    client.post(URL, json=_payload())
    cliente, bot = session.scalars(select(Mensagem).order_by(Mensagem.id)).all()
    assert (bot.tokens_entrada, bot.tokens_saida, bot.tokens_cache) == (120, 30, 800)
    assert (cliente.tokens_entrada, cliente.tokens_saida, cliente.tokens_cache) == (None,) * 3


def test_transferencia_por_palavra_nao_chama_llm_nem_grava_consumo(client, session, tenant, fake_llm):
    r = client.post(URL, json=_payload(texto="quero um atendente"))
    assert (r.json()["acao"], r.json()["texto"]) == ("transferir", TEXTO_TRANSFERENCIA_PEDIDO)
    assert fake_llm.chamadas == []
    bot = session.scalars(select(Mensagem).where(Mensagem.origem == Origem.bot)).one()
    assert bot.tokens_entrada is None


def test_sem_ia_configurada_transfere_com_consumo_zero(client, session, tenant, fake_llm):
    fake_llm._fila.append(IaNaoConfiguradaError())
    r = client.post(URL, json=_payload())
    assert (r.json()["acao"], r.json()["texto"]) == ("transferir", TEXTO_TRANSFERENCIA)
    conv = session.get(Conversa, r.json()["conversa_id"])
    assert (conv.status, conv.falhas_seguidas) == (StatusConversa.humano, 0)
    bot = session.scalars(select(Mensagem).where(Mensagem.origem == Origem.bot)).one()
    assert (bot.tokens_entrada, bot.tokens_saida, bot.tokens_cache) == (0, 0, 0)


def test_llm_falha(client, tenant, com_conhecimento, fake_llm):
    fake_llm._fila.append(LLMError("off"))
    r = client.post(URL, json=_payload())
    assert r.json()["acao"] == "responder"
    assert r.json()["texto"] == RESPOSTA_ERRO_LLM


def test_conversa_com_humano_nao_responde(client, session, tenant, com_conhecimento, fake_llm):
    conv_id = client.post(URL, json=_payload("wamid.1")).json()["conversa_id"]
    session.get(Conversa, conv_id).status = StatusConversa.humano
    session.commit()

    r = client.post(URL, json=_payload("wamid.2", "oi?"))
    assert r.json() == {
        "acao": "aguardar_humano", "telefone": TEL, "conversa_id": conv_id, "texto": None,
    }
    assert len(fake_llm.chamadas) == 1
    assert _contar(session, Mensagem) == 3  # mensagem do cliente fica salva para o humano


def test_atendente_assume_durante_a_chamada_do_agente_descarta_resposta_do_bot(
    session, tenant, com_conhecimento, monkeypatch
):
    original = conversa.agente.responder

    def responder_e_atendente_assume(sess, tid, llm, cal, conv, *args, **kw):
        r = original(sess, tid, llm, cal, conv, *args, **kw)
        with Session(session.get_bind()) as outra:  # outra requisição (portal) assume
            outra.get(Conversa, conv.id).status = StatusConversa.humano
            outra.commit()
        return r

    monkeypatch.setattr(conversa.agente, "responder", responder_e_atendente_assume)
    saida = conversa.processar(
        session, tenant.id, FakeLLM(padrao="Abrimos às 18h."), FakeCalendar(),
        MensagemEntrada(**_payload()),
    )
    assert saida.acao == "aguardar_humano"
    assert saida.texto is None
    assert session.scalars(select(Mensagem).where(Mensagem.origem == Origem.bot)).all() == []


def test_conversa_fechada_abre_nova(client, session, tenant, com_conhecimento):
    conv_id = client.post(URL, json=_payload("wamid.1")).json()["conversa_id"]
    session.get(Conversa, conv_id).status = StatusConversa.fechada
    session.commit()
    novo = client.post(URL, json=_payload("wamid.2")).json()["conversa_id"]
    assert novo != conv_id


@pytest.mark.parametrize(
    "ajuste",
    [{"telefone": "123"}, {"telefone": "+5511999990000"}, {"texto": ""}, {"wa_message_id": ""}],
)
def test_validacao(client, tenant, ajuste):
    assert client.post(URL, json={**_payload(), **ajuste}).status_code == 422


def test_corrida_no_unique_vira_ignorar(session, tenant, com_conhecimento, monkeypatch):
    # simula outro worker gravando o mesmo wa_message_id entre a checagem e o flush
    monkeypatch.setattr(conversa, "ja_processada", lambda s, t, w: False)
    entrada = MensagemEntrada(**_payload())
    llm = FakeLLMRecuperador()
    assert conversa.processar(session, tenant.id, llm, FakeCalendar(), entrada).acao == "responder"
    assert conversa.processar(session, tenant.id, llm, FakeCalendar(), entrada).acao == "ignorar"


def test_nome_preenchido_depois(session, tenant, com_conhecimento):
    llm, cal = FakeLLMRecuperador(), FakeCalendar()
    conversa.processar(session, tenant.id, llm, cal, MensagemEntrada(**_payload("w1")))
    conversa.processar(session, tenant.id, llm, cal, MensagemEntrada(**_payload("w2", nome="Ana")))
    cliente = conversa.obter_cliente(session, tenant.id, TEL, None)
    assert cliente.nome == "Ana"


def test_erro_de_banco_na_ferramenta_nao_perde_mensagens(
    client, session, tenant, com_conhecimento, fake_llm, monkeypatch
):
    def quebra(s, *a, **k):
        s.add(Cliente(tenant_id=tenant.id, telefone=TEL))  # viola o unique: sessão fica pendente
        s.flush()

    servicos.salvar_lista(session, tenant.id, [{"nome": "Limpeza de pele", "duracao_min": "60"}])
    monkeypatch.setattr("app.services.ferramentas.horarios_livres", quebra)
    chamada = ChamadaFerramenta("c1", "consultar_horarios", {**DUR, "data": "2026-12-10"})
    fake_llm._fila.extend([
        RespostaLLM(None, [chamada], {"role": "assistant", "content": None}),
        "Não consegui ver a agenda agora.",
    ])
    r = client.post(URL, json=_payload(nome="Ana"))
    assert r.status_code == 200
    corpo = r.json()
    assert (corpo["acao"], corpo["texto"]) == ("responder", "Não consegui ver a agenda agora.")
    assert '"erro"' in fake_llm.chamadas[1][-1]["content"]
    session.expire_all()
    textos = list(session.scalars(select(Mensagem.texto).order_by(Mensagem.id)))
    assert textos == ["que horas abre?", "Não consegui ver a agenda agora."]
    assert session.scalars(select(Cliente)).one().nome == "Ana"


def test_pedido_explicito_usa_variante(client, tenant, fake_llm):
    r = client.post(URL, json=_payload(texto="quero falar com uma pessoa"))
    assert (r.json()["acao"], r.json()["texto"]) == ("transferir", TEXTO_TRANSFERENCIA_PEDIDO)
    assert fake_llm.chamadas == []


def test_falhas_e_limite_usam_texto_neutro(client, session, tenant, com_conhecimento, fake_llm):
    fake_llm._fila.extend([LLMError("off"), LLMError("off")])
    client.post(URL, json=_payload("w1"))
    b = client.post(URL, json=_payload("w2", "e aí?")).json()
    assert b["texto"] == TEXTO_TRANSFERENCIA

    from datetime import UTC, datetime

    from app.services import agente

    tel = "5511900000099"
    cliente = Cliente(tenant_id=tenant.id, telefone=tel)
    session.add(cliente)
    session.flush()
    conv = Conversa(tenant_id=tenant.id, cliente_id=cliente.id)
    session.add(conv)
    session.flush()
    for _ in range(agente.LIMITE_RESPOSTAS_HORA):
        session.add(
            Mensagem(
                tenant_id=tenant.id, conversa_id=conv.id, direcao=Direcao.saida, origem=Origem.bot,
                texto="x", criado_em=datetime.now(UTC),
            )
        )
    session.commit()
    r = client.post(URL, json={"telefone": tel, "texto": "oi", "wa_message_id": "w9"})
    assert (r.json()["acao"], r.json()["texto"]) == ("transferir", TEXTO_TRANSFERENCIA)


def test_instalacao_sem_ia_transfere_pelo_webhook_sem_erro(client, session, tenant):
    from app.api.deps import get_llm_webhook
    from app.llm import IaNaoConfigurada
    from app.main import app as fastapi_app

    fastapi_app.dependency_overrides[get_llm_webhook] = IaNaoConfigurada
    r = client.post(URL, json=_payload(texto="oi, tudo bem?"))
    assert r.status_code == 200
    assert (r.json()["acao"], r.json()["texto"]) == ("transferir", TEXTO_TRANSFERENCIA)


def test_processar_com_ia_nao_configurada_real_transfere(session, tenant):
    from app.llm import IaNaoConfigurada

    r = conversa.processar(
        session, tenant.id, IaNaoConfigurada(), FakeCalendar(), MensagemEntrada(**_payload())
    )
    assert (r.acao, r.texto) == ("transferir", TEXTO_TRANSFERENCIA)
