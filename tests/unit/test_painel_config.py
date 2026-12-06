import httpx
import pytest
from cryptography.fernet import Fernet

from app.api.deps import get_whatsapp_http
from app.core.config import settings
from app.llm import IaNaoConfiguradaError, LLMError
from app.main import app as fastapi_app
from app.services.configuracao import Alteracao, atualizar, llm_chave, obter, token

AUTH = ("admin", "segredo-teste")
URL = "/painel/configuracoes"


@pytest.fixture(autouse=True)
def preparo(monkeypatch):
    monkeypatch.setattr(settings, "painel_usuario", AUTH[0])
    monkeypatch.setattr(settings, "painel_senha", AUTH[1])
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())


def _meta(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    fastapi_app.dependency_overrides[get_whatsapp_http] = lambda: http


def _configurar(session):
    atualizar(
        session,
        Alteracao(
            whatsapp_token="EAAsegredo123",
            whatsapp_phone_number_id="111",
            whatsapp_waba_id="222",
        ),
    )


@pytest.mark.parametrize(
    ("metodo", "rota"),
    [
        ("get", URL),
        ("post", URL),
        ("post", URL + "/testar"),
        ("post", URL + "/ativar"),
        ("post", URL + "/testar-ia"),
    ],
)
def test_pagina_exige_login(client, metodo, rota):
    assert getattr(client, metodo)(rota).status_code == 401


def test_pagina_mostra_mascara_e_nao_o_segredo(client, session):
    _configurar(session)
    atualizar(session, Alteracao(whatsapp_app_secret="appsecretXYZ9"))
    html = client.get(URL, auth=AUTH).text
    assert "…o123" in html and "…XYZ9" in html
    assert "EAAsegredo123" not in html and "appsecretXYZ9" not in html
    assert 'type="password"' in html and 'autocomplete="off"' in html


def test_pagina_sem_segredo_diz_nao_configurado(client):
    assert "não configurado" in client.get(URL, auth=AUTH).text


def test_msg_da_query_nao_e_ecoada(client):
    html = client.get(URL, params={"msg": "<script>alert(1)</script>"}, auth=AUTH).text
    assert "<script>alert(1)" not in html and "alert(1)" not in html
    assert "Configurações salvas" in client.get(URL, params={"msg": "salvo"}, auth=AUTH).text


def test_salvar_formulario(client, session):
    _configurar(session)
    r = client.post(
        URL,
        data={
            "negocio_nome": "Loja Boa",
            "whatsapp_phone_number_id": " 999 ",
            "whatsapp_token": "",
            "whatsapp_app_secret": "",
        },
        auth=AUTH,
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == URL + "?msg=salvo"
    session.expire_all()
    cfg = obter(session)
    assert cfg.negocio_nome == "Loja Boa"
    assert cfg.whatsapp_phone_number_id == "999"
    assert token(cfg) == "EAAsegredo123"


def test_salvar_sem_config_chave_mostra_aviso_e_nao_grava(client, session, monkeypatch):
    atualizar(session, Alteracao(negocio_nome="Antigo"))
    monkeypatch.setattr(settings, "config_chave", "")
    r = client.post(
        URL, data={"negocio_nome": "Novo", "whatsapp_token": "EAAx"}, auth=AUTH
    )
    assert r.status_code == 200 and "CONFIG_CHAVE" in r.text
    session.expire_all()
    assert obter(session).negocio_nome == "Antigo"


def test_pagina_sem_config_chave_com_segredo_guardado(client, session, monkeypatch):
    _configurar(session)
    monkeypatch.setattr(settings, "config_chave", "")
    r = client.get(URL, auth=AUTH)
    assert r.status_code == 200 and "ilegível" in r.text


def test_chave_trocada_nao_quebra_pagina(client, session, monkeypatch):
    _configurar(session)
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    r = client.get(URL, auth=AUTH)
    assert r.status_code == 200 and "ilegível" in r.text


def test_testar_conexao_ok(client, session):
    _configurar(session)
    vistos = []

    def handler(req):
        vistos.append(req)
        return httpx.Response(
            200, json={"display_phone_number": "+55 19 99999-0000", "verified_name": "Loja"}
        )

    _meta(handler)
    r = client.post(URL + "/testar", auth=AUTH)
    assert r.status_code == 200
    assert "Conectado: Loja (+55 19 99999-0000)" in r.text
    assert vistos[0].url.path == "/v23.0/111"
    assert "EAAsegredo123" not in r.text


def test_testar_com_id_da_conta_no_lugar_do_numero(client, session):
    _configurar(session)
    # a Meta aceita o ID da WABA, mas devolve campos de conta, não de número
    _meta(lambda req: httpx.Response(200, json={"id": "111", "name": "Conta", "timezone_id": "1"}))
    r = client.post(URL + "/testar", auth=AUTH)
    assert r.status_code == 200
    assert "Conectado" not in r.text
    assert "não é de um número de telefone" in r.text


def test_testar_conexao_erro_da_meta(client, session):
    _configurar(session)
    _meta(lambda req: httpx.Response(401, json={"error": {"code": 190}}))
    r = client.post(URL + "/testar", auth=AUTH)
    assert r.status_code == 200 and "Token da Meta inválido ou vencido" in r.text


def test_testar_sem_configuracao(client):
    r = client.post(URL + "/testar", auth=AUTH)
    assert r.status_code == 200 and "WhatsApp não configurado" in r.text


def test_ativar_recebimento(client, session):
    _configurar(session)
    vistos = []

    def handler(req):
        vistos.append(req)
        return httpx.Response(200, json={"success": True})

    _meta(handler)
    r = client.post(URL + "/ativar", auth=AUTH)
    assert "Recebimento ativado" in r.text
    assert vistos[0].method == "POST"
    assert vistos[0].url.path == "/v23.0/222/subscribed_apps"


def test_ativar_sem_waba_id(client, session):
    atualizar(session, Alteracao(whatsapp_token="EAA1", whatsapp_phone_number_id="111"))
    r = client.post(URL + "/ativar", auth=AUTH)
    assert r.status_code == 200 and "WABA" in r.text


def test_ativar_erro_da_meta(client, session):
    _configurar(session)
    _meta(lambda req: httpx.Response(400, json={"error": {"code": 100}}))
    r = client.post(URL + "/ativar", auth=AUTH)
    assert "ID do número ou da conta inválido" in r.text


def test_bloco_meta_tem_url_e_verify_token(client, session, monkeypatch):
    monkeypatch.setattr(settings, "n8n_webhook_url", "https://n8n.exemplo.com/")
    verify = obter(session).whatsapp_verify_token
    html = client.get(URL, auth=AUTH).text
    assert "https://n8n.exemplo.com/webhook/whatsapp" in html
    assert verify in html
    assert html.count("Copiar") >= 2


# ---- CSRF: Origin/Referer de outro site ----

def test_post_com_origin_de_outro_site_da_403(client, session):
    _configurar(session)
    r = client.post(
        URL, data={"negocio_nome": "Hack"}, auth=AUTH, headers={"Origin": "https://evil.example"}
    )
    assert r.status_code == 403
    session.expire_all()
    assert obter(session).negocio_nome != "Hack"
    rotas = (
        URL + "/testar", URL + "/ativar", URL + "/testar-ia", "/painel/conversas/1/devolver-bot"
    )
    for rota in rotas:
        r = client.post(rota, auth=AUTH, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403, rota


def test_post_com_referer_de_outro_site_da_403(client):
    r = client.post(URL, data={}, auth=AUTH, headers={"Referer": "https://evil.example/x"})
    assert r.status_code == 403


def test_post_com_origin_null_da_403(client):
    assert client.post(URL, data={}, auth=AUTH, headers={"Origin": "null"}).status_code == 403


def test_post_com_origin_do_proprio_painel_passa(client):
    for origem in ("http://testserver", "http://localhost:8000"):
        r = client.post(
            URL,
            data={"negocio_nome": "Loja"},
            auth=AUTH,
            headers={"Origin": origem},
            follow_redirects=False,
        )
        assert r.status_code == 303, origem


def test_get_com_origin_de_fora_nao_e_barrado(client):
    r = client.get(URL, auth=AUTH, headers={"Origin": "https://evil.example"})
    assert r.status_code == 200


# ---- validação dos campos ----

def test_token_colado_no_campo_de_id_e_rejeitado(client, session):
    atualizar(session, Alteracao(negocio_nome="Antigo", whatsapp_phone_number_id="111"))
    r = client.post(
        URL,
        data={"negocio_nome": "Novo", "whatsapp_phone_number_id": "EAAG" + "x" * 150},
        auth=AUTH,
    )
    assert r.status_code == 200 and 'role="alert"' in r.text
    assert 'value="Novo"' in r.text  # valor digitado (não secreto) preservado
    session.expire_all()
    cfg = obter(session)
    assert cfg.negocio_nome == "Antigo" and cfg.whatsapp_phone_number_id == "111"


@pytest.mark.parametrize(
    "campos",
    [
        {"negocio_nome": "   "},
        {"negocio_nome": "x" * 121},
        {"atendente_telefone": "123"},
        {"atendente_telefone": "+55 (11) 9999"},
        {"atendente_telefone": "1" * 16},
        {"whatsapp_waba_id": "abc"},
        {"whatsapp_phone_number_id": "1" * 41},
    ],
)
def test_campos_invalidos_nao_gravam(client, session, campos):
    atualizar(session, Alteracao(negocio_nome="Antigo"))
    r = client.post(URL, data=campos, auth=AUTH)
    assert r.status_code == 200 and 'role="alert"' in r.text
    session.expire_all()
    cfg = obter(session)
    assert cfg.negocio_nome == "Antigo" and not cfg.atendente_telefone and not cfg.whatsapp_waba_id


def test_campos_vazios_ou_validos_passam(client, session):
    r = client.post(
        URL,
        data={
            "negocio_nome": "Loja",
            "atendente_telefone": "5511988880000",
            "whatsapp_phone_number_id": "",
            "whatsapp_waba_id": "123",
        },
        auth=AUTH,
        follow_redirects=False,
    )
    assert r.status_code == 303


def test_inputs_tem_maxlength(client):
    html = client.get(URL, auth=AUTH).text
    assert html.count("maxlength=") >= 4


# ---- avisos ----

def test_aviso_quando_api_token_vazio(client):
    assert "API_TOKEN" in client.get(URL, auth=AUTH).text


def test_sem_aviso_com_api_token(client, monkeypatch):
    monkeypatch.setattr(settings, "api_token", "t")
    assert "Defina API_TOKEN" not in client.get(URL, auth=AUTH).text


def test_segredo_ilegivel_mostra_banner(client, session, monkeypatch):
    _configurar(session)
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    r = client.get(URL, auth=AUTH)
    assert "Token/segredo ilegível: a CONFIG_CHAVE mudou ou está vazia. Cole-os de novo." in r.text


def test_sem_segredo_nao_mostra_banner_de_ilegivel(client):
    assert "Token/segredo ilegível" not in client.get(URL, auth=AUTH).text


# ---- IA do assinante ----

def _ia(session, **kw):
    base = {
        "llm_provedor": "anthropic",
        "llm_modelo": "claude-haiku-5-5",
        "llm_chave": "sk-ant-segredo9876",
    }
    atualizar(session, Alteracao(**{**base, **kw}))


def test_salvar_ia_cifra_chave_e_nao_mostra_no_html(client, session):
    r = client.post(
        URL,
        data={
            "negocio_nome": "Loja",
            "llm_provedor": "anthropic",
            "llm_modelo": "claude-haiku-5-5",
            "llm_chave": "sk-ant-segredo9876",
        },
        auth=AUTH,
        follow_redirects=False,
    )
    assert r.status_code == 303
    session.expire_all()
    cfg = obter(session)
    assert cfg.llm_provedor == "anthropic" and cfg.llm_modelo == "claude-haiku-5-5"
    assert "sk-ant-segredo9876" not in cfg.llm_chave_cifrada
    assert llm_chave(cfg) == "sk-ant-segredo9876"
    html = client.get(URL, auth=AUTH).text
    assert "…9876" in html and "sk-ant-segredo9876" not in html
    assert 'value="claude-haiku-5-5"' in html
    assert "<option value=\"anthropic\" selected" in html


def test_salvar_ia_sem_chave_mantem_a_atual(client, session):
    _ia(session)
    r = client.post(
        URL,
        data={"negocio_nome": "Loja", "llm_provedor": "anthropic", "llm_modelo": "outro",
              "llm_chave": ""},
        auth=AUTH,
        follow_redirects=False,
    )
    assert r.status_code == 303
    session.expire_all()
    cfg = obter(session)
    assert llm_chave(cfg) == "sk-ant-segredo9876" and cfg.llm_modelo == "outro"


@pytest.mark.parametrize(
    "campos",
    [
        {"llm_provedor": "deepseek", "llm_modelo": "m"},
        {"llm_provedor": "openai", "llm_modelo": ""},
        {"llm_provedor": "openai", "llm_modelo": "modelo com espaço"},
        {"llm_provedor": "openai", "llm_modelo": "m;drop"},
        {"llm_provedor": "openai", "llm_modelo": "m" * 81},
    ],
)
def test_ia_invalida_da_erro_e_nao_grava(client, session, campos):
    atualizar(session, Alteracao(negocio_nome="Antigo"))
    r = client.post(
        URL, data={"negocio_nome": "Novo", "llm_chave": "sk-nao-grava", **campos}, auth=AUTH
    )
    assert r.status_code == 200 and 'role="alert"' in r.text
    assert "sk-nao-grava" not in r.text
    session.expire_all()
    cfg = obter(session)
    assert cfg.negocio_nome == "Antigo" and not cfg.llm_provedor and not cfg.llm_chave_cifrada


def test_ia_vazia_e_modelo_valido_passam(client):
    r = client.post(URL, data={"negocio_nome": "L", "llm_provedor": "", "llm_modelo": ""},
                    auth=AUTH, follow_redirects=False)
    assert r.status_code == 303
    r = client.post(URL, data={"negocio_nome": "L", "llm_provedor": "groq",
                               "llm_modelo": "llama-3.1-8b-instant"},
                    auth=AUTH, follow_redirects=False)
    assert r.status_code == 303
    r = client.post(URL, data={"negocio_nome": "L", "llm_provedor": "openai",
                               "llm_modelo": "ft:gpt-4o:org/x_1.2"},
                    auth=AUTH, follow_redirects=False)
    assert r.status_code == 303


def test_pagina_tem_secao_ia_com_ajuda(client):
    html = client.get(URL, auth=AUTH).text
    assert "Inteligência artificial" in html
    for rotulo in ("OpenAI", "Anthropic (Claude)", "Google Gemini", "Groq"):
        assert rotulo in html
    for trecho in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5",
                   "platform.openai.com", "console.anthropic.com", "aistudio.google.com",
                   "console.groq.com", "Testar IA"):
        assert trecho in html


def test_testar_ia_ok(client, session, fake_llm):
    _ia(session)
    r = client.post(URL + "/testar-ia", auth=AUTH)
    assert r.status_code == 200 and "IA respondendo (modelo claude-haiku-5-5)" in r.text
    assert len(fake_llm.chamadas) == 1
    assert "sk-ant-segredo9876" not in r.text


@pytest.mark.parametrize(
    ("erro", "esperado"),
    [
        ("anthropic: HTTP 401", "Chave de API inválida"),
        ("openai: HTTP 403", "Chave de API inválida"),
        ("openai: HTTP 404", "Modelo não encontrado"),
        ("groq: HTTP 429", "Limite ou créditos do provedor esgotados"),
        ("gemini: HTTP 500", "Erro do provedor (500)"),
        ("openai: timeout", "Erro do provedor"),
        ("gemini: HTTP 400 chave", "Chave de API inválida"),
        ("gemini: HTTP 400", "Erro do provedor (400)"),
        ("openai: HTTP 400", "Erro do provedor (400)"),
    ],
)
def test_testar_ia_erro_em_portugues_sem_ecoar_chave(client, session, fake_llm, erro, esperado):
    _ia(session)
    fake_llm.__init__([LLMError(erro + " sk-ant-segredo9876")])
    r = client.post(URL + "/testar-ia", auth=AUTH)
    assert r.status_code == 200 and esperado in r.text
    assert "sk-ant-segredo9876" not in r.text and "IA respondendo" not in r.text


def test_testar_ia_nao_configurada(client, session, fake_llm):
    fake_llm.__init__([IaNaoConfiguradaError()])
    r = client.post(URL + "/testar-ia", auth=AUTH)
    assert "IA não configurada: escolha o provedor" in r.text


def test_trocar_provedor_sem_nova_chave_nao_grava(client, session):
    _ia(session)
    r = client.post(
        URL,
        data={"negocio_nome": "Loja", "llm_provedor": "openai", "llm_modelo": "gpt-x",
              "llm_chave": ""},
        auth=AUTH,
        follow_redirects=False,
    )
    assert r.status_code == 200 and "Informe a chave de API do novo provedor." in r.text
    session.expire_all()
    cfg = obter(session)
    assert (cfg.llm_provedor, cfg.llm_modelo) == ("anthropic", "claude-haiku-5-5")
    assert llm_chave(cfg) == "sk-ant-segredo9876"


def test_consumo_do_mes(client, session):
    from datetime import UTC, datetime, timedelta

    from app.models import Cliente, Conversa, Mensagem
    from app.models.mensagem import Direcao, Origem

    cli = Cliente(telefone="5511999990000")
    session.add(cli)
    session.flush()
    conv = Conversa(cliente_id=cli.id)
    session.add(conv)
    session.flush()
    agora = datetime.now(UTC)
    inicio_mes = agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    def bot(entrada, saida, cache, quando):
        session.add(
            Mensagem(
                conversa_id=conv.id, direcao=Direcao.saida, origem=Origem.bot, texto="x",
                tokens_entrada=entrada, tokens_saida=saida, tokens_cache=cache, criado_em=quando,
            )
        )

    bot(1200, 300, 4000, agora)
    bot(800, 200, 1000, inicio_mes)
    bot(None, None, None, agora)  # transferência sem IA
    bot(99999, 99999, 99999, inicio_mes - timedelta(seconds=1))  # mês passado
    session.commit()

    html = client.get(URL, auth=AUTH).text
    assert "Consumo do mês" in html
    assert "2.000 tokens de entrada" in html
    assert "500 de saída" in html and "5.000 lidos do cache" in html
    assert "99.999" not in html and "199.998" not in html
