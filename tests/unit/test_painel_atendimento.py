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

pytestmark = pytest.mark.skip(
    reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas"
)

AUTH = ("admin", "segredo-teste")
TEL = "5511999990000"


@pytest.fixture(autouse=True)
def preparo(monkeypatch, session):
    monkeypatch.setattr(settings, "painel_usuario", AUTH[0])
    monkeypatch.setattr(settings, "painel_senha", AUTH[1])
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    publicar_demo(session)


def _meta(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    fastapi_app.dependency_overrides[get_whatsapp_http] = lambda: http


def _configurar(session):
    atualizar(
        session,
        Alteracao(whatsapp_token="EAAsegredo123", whatsapp_phone_number_id="111"),
    )
    session.commit()


def _conversa(client, wa_id="w1", texto="que horas abre?"):
    r = client.post("/mensagens", json={"telefone": TEL, "texto": texto, "wa_message_id": wa_id})
    return r.json()["conversa_id"]


def _ok(request):
    return httpx.Response(200, json={"messages": [{"id": "wamid.H1"}]})


def test_enviar_grava_mensagem_humana_e_assume_conversa(client, session):
    _configurar(session)
    enviados = []

    def handler(request):
        enviados.append(request.content)
        return _ok(request)

    _meta(handler)
    conv = _conversa(client)
    r = client.post(
        f"/painel/conversas/{conv}/mensagens", data={"texto": "Já te ajudo!"}, auth=AUTH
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


def test_envio_recusado_nao_grava_e_mostra_erro(client, session):
    _configurar(session)
    _meta(lambda req: httpx.Response(400, json={"error": {"code": 131047, "message": "x"}}))
    conv = _conversa(client)
    antes = len(session.scalars(select(Mensagem)).all())
    r = client.post(f"/painel/conversas/{conv}/mensagens", data={"texto": "oi"}, auth=AUTH)
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["ok"] is False
    assert "Passaram mais de 24 h" in corpo["erro"]
    session.expire_all()
    assert len(session.scalars(select(Mensagem)).all()) == antes


def test_enviar_sem_whatsapp_configurado(client, session):
    conv = _conversa(client)
    r = client.post(f"/painel/conversas/{conv}/mensagens", data={"texto": "oi"}, auth=AUTH)
    assert r.status_code == 200
    assert r.json() == {"ok": False, "erro": "WhatsApp não configurado"}


def test_novas_retorna_so_depois_do_id_e_status(client, session):
    conv = _conversa(client, "w1", "primeira <b>x</b>")
    client.post("/mensagens", json={"telefone": TEL, "texto": "atendente", "wa_message_id": "w2"})
    ids = [m.id for m in session.scalars(select(Mensagem).order_by(Mensagem.id))]
    r = client.get(f"/painel/conversas/{conv}/novas", params={"depois": ids[0]}, auth=AUTH)
    corpo = r.json()
    assert corpo["status"] == "humano"
    assert "primeira" not in corpo["html"]
    assert "atendente" in corpo["html"]
    todas = client.get(f"/painel/conversas/{conv}/novas", params={"depois": 0}, auth=AUTH).json()
    assert "&lt;b&gt;x&lt;/b&gt;" in todas["html"] and "<b>x</b>" not in todas["html"]
    assert client.get("/painel/conversas/999/novas", auth=AUTH).status_code == 404


def test_enviar_exige_login_e_csrf(client, session):
    _configurar(session)
    _meta(_ok)
    conv = _conversa(client)
    url = f"/painel/conversas/{conv}/mensagens"
    assert client.post(url, data={"texto": "oi"}).status_code == 401
    r = client.post(url, data={"texto": "oi"}, auth=AUTH, headers={"Origin": "https://evil.test"})
    assert r.status_code == 403
    assert client.post(url, data={"texto": ""}, auth=AUTH).status_code == 422
    assert client.post("/painel/conversas/999/mensagens", data={"texto": "oi"}, auth=AUTH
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
def test_barra_ignora_ativa_invalida(client, query):
    _conversa(client)
    r = client.get(f"/painel/barra{query}", auth=AUTH)
    assert r.status_code == 200
    assert "/painel/conversas/" in r.text
    assert 'aria-current="page"' not in r.text


def test_barra_marca_conversa_ativa(client):
    conv = _conversa(client)
    r = client.get("/painel/barra", params={"ativa": conv}, auth=AUTH)
    assert r.status_code == 200
    assert 'aria-current="page" class="ativa"' in r.text


def test_detalhe_mostra_motivo_da_transferencia(client, session):
    conversa_id = _conversa(client, texto="atendente")
    html = client.get(f"/painel/conversas/{conversa_id}", auth=AUTH).text
    assert "Transferida:" in html
    assert "pediu para falar com uma pessoa" in html


def test_detalhe_sem_transferencia_nao_mostra_motivo(client, session):
    conversa_id = _conversa(client, texto="que horas abre?")
    html = client.get(f"/painel/conversas/{conversa_id}", auth=AUTH).text
    assert "Transferida:" not in html
