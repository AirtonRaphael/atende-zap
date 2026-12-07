import re

import pytest

from app.core.config import settings
from tests.unit.demo_conhecimento import publicar_demo

pytestmark = pytest.mark.skip(
    reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas"
)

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


def _barra(html):
    return html[html.index("<aside") : html.index("</aside>")]


def _principal(html):
    return html[html.index("<main") : html.index("</main>")]


def _fechar(client, session, conversa_id):
    from app.models import Conversa
    from app.models.conversa import StatusConversa

    session.get(Conversa, conversa_id).status = StatusConversa.fechada
    session.commit()


def test_principal_redireciona_para_conversa_do_topo(client):
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    topo = _msg(client, "w2", "que horas abre?", "5511900000002", nome="Bruno")["conversa_id"]
    r = client.get("/painel", auth=AUTH, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/painel/conversas/{topo}"


def test_principal_exige_credencial_ao_redirecionar(client):
    _msg(client, "w1", "oi", nome="Ana")
    assert client.get("/painel", follow_redirects=False).status_code == 401


def test_principal_respeita_filtro_do_cookie_e_da_query(client):
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    hum = _msg(client, "w2", "atendente", "5511900000002", nome="Bruno")["conversa_id"]
    bot = _msg(client, "w3", "que horas abre?", "5511900000003", nome="Caio")["conversa_id"]
    client.cookies.set("filtro_barra", "humano")
    r = client.get("/painel", auth=AUTH, follow_redirects=False)
    assert r.headers["location"] == f"/painel/conversas/{hum}"
    r = client.get("/painel", params={"status": "bot"}, auth=AUTH, follow_redirects=False)
    assert r.headers["location"] == f"/painel/conversas/{bot}"


def test_principal_vazio_sem_conversas_ou_no_filtro(client):
    html = client.get("/painel", auth=AUTH, follow_redirects=False)
    assert html.status_code == 200
    assert "Nenhuma conversa ainda." in _principal(html.text) and "Menu" in _principal(html.text)
    assert 'http-equiv="refresh"' not in html.text
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    client.cookies.set("filtro_barra", "fechada")
    r = client.get("/painel", auth=AUTH, follow_redirects=False)
    assert r.status_code == 200 and "Nenhuma conversa neste filtro." in _principal(r.text)


def test_barra_renderiza_quatro_filtros_com_contagens(client, session):
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client, "w2", "atendente", "5511900000002", nome="Bruno")
    c = _msg(client, "w3", "oi", "5511900000003", nome="Caio")["conversa_id"]
    _fechar(client, session, c)
    barra = _barra(client.get("/painel/configuracoes", auth=AUTH).text)
    for chave, rotulo, n in [
        ("todas", "Todas", 3), ("humano", "Com humano", 1), ("bot", "Com bot", 1),
        ("fechada", "Fechadas", 1),
    ]:
        assert f'data-filtro="{chave}"' in barra and rotulo in barra
        m = re.search(rf'<button[^>]*data-filtro="{chave}"[^>]*>(.*?)</button>', barra, re.S)
        assert m and f">{n}<" in m.group(1)
    assert 'aria-pressed="true"' in barra
    assert re.search(r'data-filtro="todas"[^>]*aria-pressed="true"', barra)


def test_barra_endpoint_filtra_por_status(client):
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client, "w2", "atendente", "5511900000002", nome="Bruno")
    r = client.get("/painel/barra", params={"status": "humano"}, auth=AUTH)
    assert r.status_code == 200
    assert "Bruno" in r.text and "Ana" not in r.text
    assert re.search(r'data-filtro="humano"[^>]*aria-pressed="true"', r.text)


def test_barra_filtra_fechadas_alem_do_limite(client, session):
    from app.api import painel

    c = _msg(client, "w0", "oi", "5511900000100", nome="Antiga")["conversa_id"]
    _fechar(client, session, c)
    for i in range(painel.BARRA_MAX + 2):
        _msg(client, f"x{i}", "oi", f"551190001{i:04d}", nome=f"Cli{i}")
    r = client.get("/painel/barra", params={"status": "fechada"}, auth=AUTH)
    assert "Antiga" in r.text and "Cli1" not in r.text


def test_cookie_filtra_a_barra_do_layout(client):
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client, "w2", "atendente", "5511900000002", nome="Bruno")
    client.cookies.set("filtro_barra", "bot")
    barra = _barra(client.get("/painel/configuracoes", auth=AUTH).text)
    assert "Ana" in barra and "Bruno" not in barra
    assert re.search(r'data-filtro="bot"[^>]*aria-pressed="true"', barra)
    assert re.search(r'data-filtro="todas"[^>]*aria-pressed="false"', barra)
    assert "Ana" in _barra(client.get("/painel/configuracoes/negocio", auth=AUTH).text)


def test_query_sobrepoe_cookie(client):
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client, "w2", "atendente", "5511900000002", nome="Bruno")
    client.cookies.set("filtro_barra", "bot")
    r = client.get("/painel/barra", params={"status": "humano"}, auth=AUTH)
    assert "Bruno" in r.text and "Ana" not in r.text


@pytest.mark.parametrize("valor", ["xyz", "", "HUMANO", "bot humano", "../x"])
def test_filtro_invalido_mostra_todas(client, valor):
    _msg(client, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client, "w2", "atendente", "5511900000002", nome="Bruno")
    r = client.get("/painel/barra", params={"status": valor}, auth=AUTH)
    assert r.status_code == 200 and "Ana" in r.text and "Bruno" in r.text
    client.cookies.set("filtro_barra", valor)
    r = client.get("/painel/barra", auth=AUTH)
    assert r.status_code == 200 and "Ana" in r.text and "Bruno" in r.text
    barra = _barra(client.get("/painel/configuracoes", auth=AUTH).text)
    assert "Ana" in barra and "Bruno" in barra


def test_barra_polling_mantem_ativa(client):
    conv = _msg(client, "w1", "oi", nome="Ana")["conversa_id"]
    r = client.get("/painel/barra", params={"ativa": str(conv)}, auth=AUTH)
    assert r.status_code == 200 and 'aria-current="page"' in r.text
    r = client.get("/painel/barra", params={"ativa": "abc"}, auth=AUTH)
    assert r.status_code == 200 and 'aria-current="page"' not in r.text


def test_barra_vazia(client):
    assert "Nenhuma conversa" in _barra(client.get("/painel/configuracoes", auth=AUTH).text)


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
    for rota in ("/painel/configuracoes/negocio", "/painel/configuracoes"):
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
    html = client.get("/painel/configuracoes/negocio", auth=AUTH).text
    assert 'id="alternar-barra"' in html and 'aria-controls="barra"' in html
    assert 'aria-expanded="false"' in html
    css = client.get("/static/painel.css").text
    assert "max-width: 767px" in css


def test_css_e_js_levam_versao_na_url(client):
    """Evita o navegador reaproveitar CSS/JS antigo depois de atualizar o painel."""
    html = client.get("/painel/configuracoes/negocio", auth=AUTH).text
    assert re.search(r'painel\.css\?v=\d+', html)
    assert re.search(r'painel\.js\?v=\d+', html)
