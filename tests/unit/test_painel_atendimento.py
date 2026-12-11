import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.api.deps import get_whatsapp_http
from app.core.config import settings
from app.main import app as fastapi_app
from app.models import Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.models.mensagem import Origem
from app.services import handoff
from app.services.configuracao import Alteracao, atualizar
from tests.unit.demo_conhecimento import publicar_demo

AUTH = ("admin", "segredo-teste")
TEL = "5511999990000"


@pytest.fixture(autouse=True)
def preparo(monkeypatch, session, tenant):
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    publicar_demo(session, tenant.id)


def _meta(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    fastapi_app.dependency_overrides[get_whatsapp_http] = lambda: http


def _configurar(session, tenant):
    atualizar(
        session,
        tenant.id,
        Alteracao(whatsapp_token="EAAsegredo123", whatsapp_phone_number_id="111"),
    )
    session.commit()


def _conversa(client, wa_id="w1", texto="que horas abre?"):
    r = client.post("/mensagens/teste", json={"telefone": TEL, "texto": texto, "wa_message_id": wa_id})
    return r.json()["conversa_id"]


def _ok(request):
    return httpx.Response(200, json={"messages": [{"id": "wamid.H1"}]})


def test_enviar_grava_mensagem_humana_e_assume_conversa(client_autenticado, session, tenant):
    _configurar(session, tenant)
    enviados = []

    def handler(request):
        enviados.append(request.content)
        return _ok(request)

    _meta(handler)
    conv = _conversa(client_autenticado)
    r = client_autenticado.post(
        f"/painel/conversas/{conv}/mensagens", data={"texto": "Já te ajudo!"}
    )
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["ok"] is True
    session.expire_all()
    msg = session.get(Mensagem, corpo["id"])
    assert msg.origem == Origem.humano and msg.texto == "Já te ajudo!"
    assert msg.wa_message_id == "wamid.H1"
    assert session.get(Conversa, conv).status == StatusConversa.humano
    assert len(enviados) == 1 and "Já te ajudo!" in enviados[0].decode()


def test_envio_recusado_nao_grava_e_mostra_erro(client_autenticado, session, tenant):
    _configurar(session, tenant)
    _meta(lambda req: httpx.Response(400, json={"error": {"code": 131047, "message": "x"}}))
    conv = _conversa(client_autenticado)
    antes = len(session.scalars(select(Mensagem)).all())
    r = client_autenticado.post(f"/painel/conversas/{conv}/mensagens", data={"texto": "oi"})
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["ok"] is False
    assert "Passaram mais de 24 h" in corpo["erro"]
    session.expire_all()
    assert len(session.scalars(select(Mensagem)).all()) == antes


def test_enviar_sem_whatsapp_configurado(client_autenticado, session):
    conv = _conversa(client_autenticado)
    r = client_autenticado.post(f"/painel/conversas/{conv}/mensagens", data={"texto": "oi"})
    assert r.status_code == 200
    assert r.json() == {"ok": False, "erro": "WhatsApp não configurado"}


def test_novas_retorna_so_depois_do_id_e_status(client_autenticado, session):
    conv = _conversa(client_autenticado, "w1", "primeira <b>x</b>")
    client_autenticado.post("/mensagens/teste", json={"telefone": TEL, "texto": "atendente", "wa_message_id": "w2"})
    ids = [m.id for m in session.scalars(select(Mensagem).order_by(Mensagem.id))]
    r = client_autenticado.get(f"/painel/conversas/{conv}/novas", params={"depois": ids[0]})
    corpo = r.json()
    assert corpo["status"] == "humano"
    assert "primeira" not in corpo["html"]
    assert "atendente" in corpo["html"]
    todas = client_autenticado.get(f"/painel/conversas/{conv}/novas", params={"depois": 0}).json()
    assert "&lt;b&gt;x&lt;/b&gt;" in todas["html"] and "<b>x</b>" not in todas["html"]
    assert client_autenticado.get("/painel/conversas/999/novas").status_code == 404


def test_enviar_exige_login_e_csrf(client_autenticado, session, tenant):
    _configurar(session, tenant)
    _meta(_ok)
    conv = _conversa(client_autenticado)
    url = f"/painel/conversas/{conv}/mensagens"
    sem_login = client_autenticado.__class__(fastapi_app)
    assert sem_login.post(url, data={"texto": "oi"}).status_code == 401
    r = client_autenticado.post(url, data={"texto": "oi"}, headers={"Origin": "https://evil.test"})
    assert r.status_code == 403
    assert client_autenticado.post(url, data={"texto": ""}).status_code == 422
    assert client_autenticado.post("/painel/conversas/999/mensagens", data={"texto": "oi"}
                       ).status_code == 404


def test_transferir_grava_transferida_em():
    conversa = Conversa(cliente_id=1)
    assert conversa.transferida_em is None
    handoff.transferir(conversa, handoff.MotivoTransferencia.pedido_cliente)
    assert conversa.transferida_em is not None


@pytest.mark.parametrize(
    "query", ["", "?ativa=", "?ativa=abc", "?ativa=%C2%B2", "?ativa=" + "1" * 5000,
              "?ativa=%D9%A1%D9%A2"]
)
def test_barra_ignora_ativa_invalida(client_autenticado, query):
    _conversa(client_autenticado)
    r = client_autenticado.get(f"/painel/barra{query}")
    assert r.status_code == 200
    assert "/painel/conversas/" in r.text
    assert 'aria-current="page"' not in r.text


def test_barra_marca_conversa_ativa(client_autenticado):
    conv = _conversa(client_autenticado)
    r = client_autenticado.get("/painel/barra", params={"ativa": conv})
    assert r.status_code == 200
    assert 'aria-current="page" class="ativa"' in r.text


def test_detalhe_mostra_motivo_da_transferencia(client_autenticado, session):
    conversa_id = _conversa(client_autenticado, texto="atendente")
    html = client_autenticado.get(f"/painel/conversas/{conversa_id}").text
    assert "Transferida:" in html
    assert "pediu para falar com uma pessoa" in html


def test_detalhe_sem_transferencia_nao_mostra_motivo(client_autenticado, session):
    conversa_id = _conversa(client_autenticado, texto="que horas abre?")
    html = client_autenticado.get(f"/painel/conversas/{conversa_id}").text
    assert "Transferida:" not in html
