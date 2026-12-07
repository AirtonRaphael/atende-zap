import re

import pytest

from app.core.config import settings
from tests.unit.demo_conhecimento import publicar_demo

TEL = "5511999990000"


@pytest.fixture(autouse=True)
def config_painel(session, tenant):
    publicar_demo(session, tenant.id)


def _msg(client_autenticado, wa_id, texto, telefone=TEL, nome=None):
    corpo = {"telefone": telefone, "texto": texto, "wa_message_id": wa_id}
    if nome:
        corpo["nome"] = nome
    return client_autenticado.post("/mensagens/teste", json=corpo).json()


def test_painel_sem_cookie_exige_login(client):
    r = client.get("/painel", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_painel_com_cookie_invalido_exige_login(client):
    client.cookies.set("access_token", "token-invalido-qualquer")
    r = client.get("/painel", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_painel_usuario_admin_nao_acessa_o_painel_do_assinante(client, session):
    from app.models.usuario import RoleUsuario
    from app.services import usuarios

    admin = usuarios.criar(session, "dono@plataforma.com", "senha-forte-1", RoleUsuario.admin)
    session.commit()
    r = client.post(
        "/login", content=f"email={admin.email}&senha=senha-forte-1",
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert client.get("/painel", follow_redirects=False).status_code == 403


def _barra(html):
    return html[html.index("<aside") : html.index("</aside>")]


def _principal(html):
    return html[html.index("<main") : html.index("</main>")]


def _fechar(client, session, conversa_id):
    from app.models import Conversa
    from app.models.conversa import StatusConversa

    session.get(Conversa, conversa_id).status = StatusConversa.fechada
    session.commit()


def test_principal_redireciona_para_conversa_do_topo(client_autenticado):
    _msg(client_autenticado, "w1", "que horas abre?", "5511900000001", nome="Ana")
    topo = _msg(client_autenticado, "w2", "que horas abre?", "5511900000002", nome="Bruno")["conversa_id"]
    r = client_autenticado.get("/painel", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/painel/conversas/{topo}"


def test_principal_exige_credencial_ao_redirecionar(client):
    _msg(client, "w1", "oi", nome="Ana")
    r = client.get("/painel", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_principal_respeita_filtro_do_cookie_e_da_query(client_autenticado):
    _msg(client_autenticado, "w1", "que horas abre?", "5511900000001", nome="Ana")
    hum = _msg(client_autenticado, "w2", "atendente", "5511900000002", nome="Bruno")["conversa_id"]
    bot = _msg(client_autenticado, "w3", "que horas abre?", "5511900000003", nome="Caio")["conversa_id"]
    client_autenticado.cookies.set("filtro_barra", "humano")
    r = client_autenticado.get("/painel", follow_redirects=False)
    assert r.headers["location"] == f"/painel/conversas/{hum}"
    r = client_autenticado.get("/painel", params={"status": "bot"}, follow_redirects=False)
    assert r.headers["location"] == f"/painel/conversas/{bot}"


def test_principal_vazio_sem_conversas_ou_no_filtro(client_autenticado):
    html = client_autenticado.get("/painel", follow_redirects=False)
    assert html.status_code == 200
    assert "Nenhuma conversa ainda." in _principal(html.text) and "Menu" in _principal(html.text)
    assert 'http-equiv="refresh"' not in html.text
    _msg(client_autenticado, "w1", "que horas abre?", "5511900000001", nome="Ana")
    client_autenticado.cookies.set("filtro_barra", "fechada")
    r = client_autenticado.get("/painel", follow_redirects=False)
    assert r.status_code == 200 and "Nenhuma conversa neste filtro." in _principal(r.text)


def test_barra_renderiza_quatro_filtros_com_contagens(client_autenticado, session):
    _msg(client_autenticado, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client_autenticado, "w2", "atendente", "5511900000002", nome="Bruno")
    c = _msg(client_autenticado, "w3", "oi", "5511900000003", nome="Caio")["conversa_id"]
    _fechar(client_autenticado, session, c)
    barra = _barra(client_autenticado.get("/painel/configuracoes").text)
    for chave, rotulo, n in [
        ("todas", "Todas", 3), ("humano", "Com humano", 1), ("bot", "Com bot", 1),
        ("fechada", "Fechadas", 1),
    ]:
        assert f'data-filtro="{chave}"' in barra and rotulo in barra
        m = re.search(rf'<button[^>]*data-filtro="{chave}"[^>]*>(.*?)</button>', barra, re.S)
        assert m and f">{n}<" in m.group(1)
    assert 'aria-pressed="true"' in barra
    assert re.search(r'data-filtro="todas"[^>]*aria-pressed="true"', barra)


def test_barra_endpoint_filtra_por_status(client_autenticado):
    _msg(client_autenticado, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client_autenticado, "w2", "atendente", "5511900000002", nome="Bruno")
    r = client_autenticado.get("/painel/barra", params={"status": "humano"})
    assert r.status_code == 200
    assert "Bruno" in r.text and "Ana" not in r.text
    assert re.search(r'data-filtro="humano"[^>]*aria-pressed="true"', r.text)


def test_barra_filtra_fechadas_alem_do_limite(client_autenticado, session):
    from app.api import painel

    c = _msg(client_autenticado, "w0", "oi", "5511900000100", nome="Antiga")["conversa_id"]
    _fechar(client_autenticado, session, c)
    for i in range(painel.BARRA_MAX + 2):
        _msg(client_autenticado, f"x{i}", "oi", f"551190001{i:04d}", nome=f"Cli{i}")
    r = client_autenticado.get("/painel/barra", params={"status": "fechada"})
    assert "Antiga" in r.text and "Cli1" not in r.text


def test_cookie_filtra_a_barra_do_layout(client_autenticado):
    _msg(client_autenticado, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client_autenticado, "w2", "atendente", "5511900000002", nome="Bruno")
    client_autenticado.cookies.set("filtro_barra", "bot")
    barra = _barra(client_autenticado.get("/painel/configuracoes").text)
    assert "Ana" in barra and "Bruno" not in barra
    assert re.search(r'data-filtro="bot"[^>]*aria-pressed="true"', barra)
    assert re.search(r'data-filtro="todas"[^>]*aria-pressed="false"', barra)
    assert "Ana" in _barra(client_autenticado.get("/painel/configuracoes/negocio").text)


def test_query_sobrepoe_cookie(client_autenticado):
    _msg(client_autenticado, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client_autenticado, "w2", "atendente", "5511900000002", nome="Bruno")
    client_autenticado.cookies.set("filtro_barra", "bot")
    r = client_autenticado.get("/painel/barra", params={"status": "humano"})
    assert "Bruno" in r.text and "Ana" not in r.text


@pytest.mark.parametrize("valor", ["xyz", "", "HUMANO", "bot humano", "../x"])
def test_filtro_invalido_mostra_todas(client_autenticado, valor):
    _msg(client_autenticado, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client_autenticado, "w2", "atendente", "5511900000002", nome="Bruno")
    r = client_autenticado.get("/painel/barra", params={"status": valor})
    assert r.status_code == 200 and "Ana" in r.text and "Bruno" in r.text
    client_autenticado.cookies.set("filtro_barra", valor)
    r = client_autenticado.get("/painel/barra")
    assert r.status_code == 200 and "Ana" in r.text and "Bruno" in r.text
    barra = _barra(client_autenticado.get("/painel/configuracoes").text)
    assert "Ana" in barra and "Bruno" in barra


def test_barra_polling_mantem_ativa(client_autenticado):
    conv = _msg(client_autenticado, "w1", "oi", nome="Ana")["conversa_id"]
    r = client_autenticado.get("/painel/barra", params={"ativa": str(conv)})
    assert r.status_code == 200 and 'aria-current="page"' in r.text
    r = client_autenticado.get("/painel/barra", params={"ativa": "abc"})
    assert r.status_code == 200 and 'aria-current="page"' not in r.text


def test_barra_vazia(client_autenticado):
    assert "Nenhuma conversa" in _barra(client_autenticado.get("/painel/configuracoes").text)


def test_detalhe_mostra_historico_e_botao(client_autenticado):
    conv = _msg(client_autenticado, "w1", "quero falar com um atendente", nome="Ana")["conversa_id"]
    html = client_autenticado.get(f"/painel/conversas/{conv}").text
    assert "quero falar com um atendente" in html
    assert "Claro! Só um instante, já te respondo." in html
    assert "Devolver para o bot" in html


def test_detalhe_escapa_html_do_cliente(client_autenticado):
    conv = _msg(client_autenticado, "w1", "<script>alert(1)</script> atendente")["conversa_id"]
    html = client_autenticado.get(f"/painel/conversas/{conv}").text
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_devolver_bot_redireciona_e_volta_a_responder(client_autenticado):
    conv = _msg(client_autenticado, "w1", "atendente")["conversa_id"]
    r = client_autenticado.post(
        f"/painel/conversas/{conv}/devolver-bot", follow_redirects=False
    )
    assert r.status_code == 303
    assert r.headers["location"] == f"/painel/conversas/{conv}"
    html = client_autenticado.get(f"/painel/conversas/{conv}").text
    assert "Devolver para o bot" not in html
    assert _msg(client_autenticado, "w2", "que horas abre?")["acao"] == "responder"


def test_devolver_bot_em_conversa_com_bot_nao_muda(client_autenticado):
    conv = _msg(client_autenticado, "w1", "que horas abre?")["conversa_id"]
    r = client_autenticado.post(f"/painel/conversas/{conv}/devolver-bot")
    assert r.status_code == 200  # segue o redirect


def test_404(client_autenticado):
    assert client_autenticado.get("/painel/conversas/999").status_code == 404
    assert client_autenticado.post("/painel/conversas/999/devolver-bot").status_code == 404


def test_css_servido(client):
    r = client.get("/static/painel.css")
    assert r.status_code == 200 and "--color-brand-500" in r.text


def test_barra_lateral_lista_conversas_com_status_e_hora(client_autenticado):
    _msg(client_autenticado, "w1", "que horas abre?", "5511900000001", nome="Ana")
    _msg(client_autenticado, "w2", "atendente", "5511900000002", nome="Bruno")
    for rota in ("/painel/configuracoes/negocio", "/painel/configuracoes"):
        html = client_autenticado.get(rota).text
        barra = html[html.index('<aside') : html.index("</aside>")]
        assert "Ana" in barra and "Bruno" in barra
        assert "status-bot" in barra and "status-humano" in barra
        assert "<time" in barra
        assert 'href="/painel"' in barra and 'href="/painel/configuracoes"' in barra


def test_barra_lateral_no_detalhe_marca_a_conversa_aberta(client_autenticado):
    conv = _msg(client_autenticado, "w1", "oi", nome="Ana")["conversa_id"]
    html = client_autenticado.get(f"/painel/conversas/{conv}").text
    assert "<aside" in html and 'aria-current="page"' in html


def test_barra_vira_menu_no_celular(client_autenticado):
    html = client_autenticado.get("/painel/configuracoes/negocio").text
    assert 'id="alternar-barra"' in html and 'aria-controls="barra"' in html
    assert 'aria-expanded="false"' in html
    css = client_autenticado.get("/static/painel.css").text
    assert "max-width:767px" in css


def test_css_e_js_levam_versao_na_url(client_autenticado):
    """Evita o navegador reaproveitar CSS/JS antigo depois de atualizar o painel."""
    html = client_autenticado.get("/painel/configuracoes/negocio").text
    assert re.search(r'painel\.css\?v=\d+', html)
    assert re.search(r'painel\.js\?v=\d+', html)


def test_painel_sem_aviso_quando_trial_esta_longe_do_fim(client_autenticado):
    html = client_autenticado.get("/painel").text
    assert "período de testes" not in html


def test_painel_avisa_quando_trial_vence_em_1_dia(client_autenticado, tenant, session):
    from datetime import timedelta

    from app.core.config import settings

    tenant.criado_em = tenant.criado_em - timedelta(days=settings.trial_dias - 1)
    session.commit()

    html = client_autenticado.get("/painel").text
    assert "Seu período de testes expira em" in html
    assert "expirou" not in html


def test_painel_avisa_quando_trial_ja_venceu(client_autenticado, tenant, session):
    from datetime import timedelta

    from app.core.config import settings

    tenant.criado_em = tenant.criado_em - timedelta(days=settings.trial_dias + 1)
    session.commit()

    html = client_autenticado.get("/painel").text
    assert "Seu período de testes expirou em" in html


def test_painel_nao_avisa_quando_tenant_esta_ativo(client_autenticado, tenant, session):
    from datetime import timedelta

    from app.core.config import settings
    from app.models.tenant import StatusTenant

    tenant.criado_em = tenant.criado_em - timedelta(days=settings.trial_dias + 1)
    tenant.status = StatusTenant.ativo
    session.commit()

    html = client_autenticado.get("/painel").text
    assert "período de testes" not in html
