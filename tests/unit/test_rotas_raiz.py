"""Rota raiz (/) e redirecionamento automático a partir de /login quando já há sessão."""


def test_raiz_sem_sessao_vai_para_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_raiz_assinante_logado_vai_para_painel(client_autenticado):
    r = client_autenticado.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/painel"


def test_raiz_admin_logado_vai_para_admin(client_admin_autenticado):
    r = client_admin_autenticado.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"


def test_login_ja_autenticado_redireciona_em_vez_de_mostrar_form(client_autenticado):
    r = client_autenticado.get("/login", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/painel"


def test_login_sem_sessao_mostra_form(client):
    r = client.get("/login")
    assert r.status_code == 200 and "<form" in r.text
