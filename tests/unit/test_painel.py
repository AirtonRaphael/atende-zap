import pytest

from app.core.config import settings
from tests.unit.demo_conhecimento import publicar_demo

AUTH = ("admin", "segredo-teste")
TEL = "5511999990000"


@pytest.fixture(autouse=True)
def config_painel(monkeypatch, session):
    monkeypatch.setattr(settings, "painel_usuario", AUTH[0])
    monkeypatch.setattr(settings, "painel_senha", AUTH[1])
    publicar_demo(session)


def _msg(client, wa_id, texto, telefone=TEL, nome=None):
    corpo = {"telefone": telefone, "texto": texto, "wa_message_id": wa_id}
    if nome:
        corpo["nome"] = nome
    return client.post("/mensagens", json=corpo).json()


@pytest.mark.parametrize("auth", [None, ("admin", "errada"), ("outro", AUTH[1])])
def test_painel_exige_credencial(client, auth):
    r = client.get("/painel", auth=auth)
    assert r.status_code == 401
    assert "Basic" in r.headers["www-authenticate"]


def test_sem_senha_configurada_bloqueia(client, monkeypatch):
    monkeypatch.setattr(settings, "painel_senha", "")
    assert client.get("/painel", auth=("admin", "")).status_code == 401


def test_lista_mostra_conversas_e_filtra(client):
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client, "w2", "atendente", "5511900000002", nome="Bruno")

    html = client.get("/painel", auth=AUTH).text
    assert "Ana" in html and "Bruno" in html
    assert "Abrimos às 18h." in html  # prévia da última mensagem

    html = client.get("/painel", params={"status": "humano"}, auth=AUTH).text
    principal = html[html.index("<main>") :]  # a barra lateral lista todas as conversas
    assert "Bruno" in principal and "Ana" not in principal


def test_lista_vazia(client):
    assert "Nenhuma conversa ainda" in client.get("/painel", auth=AUTH).text


def test_detalhe_mostra_historico_e_botao(client):
    conv = _msg(client, "w1", "quero falar com um atendente", nome="Ana")["conversa_id"]
    html = client.get(f"/painel/conversas/{conv}", auth=AUTH).text
    assert "quero falar com um atendente" in html
    assert "Claro! Só um instante, já te respondo." in html
    assert "Devolver para o bot" in html


def test_detalhe_escapa_html_do_cliente(client):
    conv = _msg(client, "w1", "<script>alert(1)</script> atendente")["conversa_id"]
    html = client.get(f"/painel/conversas/{conv}", auth=AUTH).text
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_devolver_bot_redireciona_e_volta_a_responder(client):
    conv = _msg(client, "w1", "atendente")["conversa_id"]
    r = client.post(
        f"/painel/conversas/{conv}/devolver-bot", auth=AUTH, follow_redirects=False
    )
    assert r.status_code == 303
    assert r.headers["location"] == f"/painel/conversas/{conv}"
    html = client.get(f"/painel/conversas/{conv}", auth=AUTH).text
    assert "Devolver para o bot" not in html
    assert _msg(client, "w2", "que horas abre?")["acao"] == "responder"


def test_devolver_bot_em_conversa_com_bot_nao_muda(client):
    conv = _msg(client, "w1", "que horas abre?")["conversa_id"]
    r = client.post(f"/painel/conversas/{conv}/devolver-bot", auth=AUTH)
    assert r.status_code == 200  # segue o redirect


def test_404(client):
    assert client.get("/painel/conversas/999", auth=AUTH).status_code == 404
    assert client.post("/painel/conversas/999/devolver-bot", auth=AUTH).status_code == 404


def test_css_servido(client):
    r = client.get("/static/painel.css")
    assert r.status_code == 200 and "--verde" in r.text


def test_barra_lateral_lista_conversas_com_status_e_hora(client):
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client, "w2", "atendente", "5511900000002", nome="Bruno")
    for rota in ("/painel", "/painel/configuracoes/negocio"):
        html = client.get(rota, auth=AUTH).text
        barra = html[html.index('<aside') : html.index("</aside>")]
        assert "Ana" in barra and "Bruno" in barra
        assert "status-bot" in barra and "status-humano" in barra
        assert "<time" in barra
        assert 'href="/painel"' in barra and 'href="/painel/configuracoes"' in barra


def test_barra_lateral_no_detalhe_marca_a_conversa_aberta(client):
    conv = _msg(client, "w1", "oi", nome="Ana")["conversa_id"]
    html = client.get(f"/painel/conversas/{conv}", auth=AUTH).text
    assert "<aside" in html and 'aria-current="page"' in html


def test_barra_vira_menu_no_celular(client):
    html = client.get("/painel", auth=AUTH).text
    assert 'id="alternar-barra"' in html and 'aria-controls="barra"' in html
    assert 'aria-expanded="false"' in html
    css = client.get("/static/painel.css").text
    assert "max-width: 767px" in css
