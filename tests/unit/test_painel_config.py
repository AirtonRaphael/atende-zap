import httpx
import pytest
from cryptography.fernet import Fernet

from app.api.deps import get_whatsapp_http
from app.core.config import settings
from app.llm import IaNaoConfiguradaError, LLMError
from app.main import app as fastapi_app
from app.services.configuracao import Alteracao, atualizar, llm_chave, obter, token

URL = "/painel/configuracoes"
NEG, DADOS, INFO, APR, WA, IA = (
    f"{URL}/{a}"
    for a in ("negocio", "dados", "informacoes", "aprendizados", "whatsapp", "ia")
)


@pytest.fixture(autouse=True)
def preparo(monkeypatch, tenant):
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())


def _meta(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    fastapi_app.dependency_overrides[get_whatsapp_http] = lambda: http


def _configurar(session, tenant):
    atualizar(
        session,
        tenant.id,
        Alteracao(
            whatsapp_token="EAAsegredo123",
            whatsapp_phone_number_id="111",
            whatsapp_waba_id="222",
        ),
    )
    session.commit()


@pytest.mark.parametrize(
    ("metodo", "rota"),
    [
        ("get", URL),
        ("get", NEG), ("get", INFO), ("get", APR), ("get", WA), ("get", IA),
        ("post", NEG), ("post", INFO), ("post", WA), ("post", IA),
        ("post", INFO + "/organizar"), ("post", INFO + "/publicar"), ("post", INFO + "/nos/1"),
        ("post", URL + "/testar"),
        ("post", URL + "/ativar"),
        ("post", URL + "/testar-ia"),
    ],
)
def test_pagina_exige_login(client, tenant, metodo, rota):
    # `/painel/configuracoes` sem aba redireciona pra "negocio" antes mesmo de checar login;
    # por isso seguimos os redirects e conferimos o destino final, não o primeiro salto.
    r = getattr(client, metodo)(rota)
    assert r.status_code == 200 and r.url.path == "/login"


def test_pagina_mostra_mascara_e_nao_o_segredo(client_autenticado, session, tenant):
    _configurar(session, tenant)
    atualizar(session, tenant.id, Alteracao(whatsapp_app_secret="appsecretXYZ9"))
    session.commit()
    html = client_autenticado.get(WA).text
    assert "…o123" in html and "…XYZ9" in html
    assert "EAAsegredo123" not in html and "appsecretXYZ9" not in html
    assert 'type="password"' in html and 'autocomplete="off"' in html


def test_pagina_sem_segredo_diz_nao_configurado(client_autenticado):
    assert "não configurado" in client_autenticado.get(WA).text


def test_msg_da_query_nao_e_ecoada(client_autenticado):
    html = client_autenticado.get(NEG, params={"msg": "<script>alert(1)</script>"}).text
    assert "<script>alert(1)" not in html and "alert(1)" not in html
    assert "Configurações salvas" in client_autenticado.get(NEG, params={"msg": "salvo"}).text


def test_salvar_formulario(client_autenticado, session, tenant):
    _configurar(session, tenant)
    r = client_autenticado.post(
        WA,
        data={
            "whatsapp_phone_number_id": " 999 ",
            "whatsapp_token": "",
            "whatsapp_app_secret": "",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == WA + "?msg=salvo"
    session.expire_all()
    cfg = obter(session, tenant.id)
    assert cfg.whatsapp_phone_number_id == "999"
    assert token(cfg) == "EAAsegredo123"


def test_salvar_negocio_grava_nome_e_telefone(client_autenticado, session, tenant):
    r = client_autenticado.post(
        NEG,
        data={"negocio_nome": "Loja Boa", "atendente_telefone": "5511988887777"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == NEG + "?msg=salvo"
    session.expire_all()
    cfg = obter(session, tenant.id)
    assert (cfg.negocio_nome, cfg.atendente_telefone) == ("Loja Boa", "5511988887777")


def test_salvar_uma_aba_nao_apaga_campos_das_outras(client_autenticado, session, tenant):
    _configurar(session, tenant)
    atualizar(
        session,
        tenant.id,
        Alteracao(negocio_nome="Loja", atendente_telefone="5511988887777",
                  llm_provedor="anthropic", llm_modelo="claude-haiku-5-5", llm_chave="sk-ant-x"),
    )
    session.commit()
    for rota, dados in (
        (NEG, {"negocio_nome": "Outra"}),
        (WA, {"whatsapp_phone_number_id": "333"}),
        (IA, {"llm_provedor": "anthropic", "llm_modelo": "outro"}),
    ):
        assert client_autenticado.post(rota, data=dados, follow_redirects=False).status_code == 303
    session.expire_all()
    cfg = obter(session, tenant.id)
    assert cfg.negocio_nome == "Outra" and cfg.atendente_telefone == "5511988887777"
    assert cfg.whatsapp_phone_number_id == "333" and cfg.whatsapp_waba_id == "222"
    assert token(cfg) == "EAAsegredo123" and cfg.llm_modelo == "outro"
    assert llm_chave(cfg) == "sk-ant-x"


def test_configuracoes_redireciona_para_negocio(client):
    r = client.get(URL, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == NEG


def test_aba_invalida_da_404(client_autenticado):
    assert client_autenticado.get(URL + "/foo").status_code == 404
    assert client_autenticado.post(URL + "/foo", data={}).status_code == 404
    assert client_autenticado.post(APR, data={}).status_code == 404
    assert client_autenticado.post(DADOS, data={}).status_code == 404  # só as rotas de seção


@pytest.mark.parametrize("rota", [NEG, DADOS, INFO, APR, WA, IA])
def test_abas_renderizam_com_menu_e_barra(client_autenticado, rota):
    html = client_autenticado.get(rota).text
    for aba in ("negocio", "dados", "informacoes", "aprendizados", "whatsapp", "ia"):
        assert f'href="/painel/configuracoes/{aba}"' in html
    assert 'aria-current="page"' in html
    assert 'href="/painel"' in html  # barra lateral: Conversas


def test_aprendizados_placeholder(client_autenticado):
    assert "Nenhum aprendizado pendente" in client_autenticado.get(APR).text


def test_negocio_nao_tem_campos_de_horario(client_autenticado):
    html = client_autenticado.get(NEG).text
    assert "agenda_" not in html and "Horário" not in html
    assert 'name="negocio_nome"' in html and 'name="atendente_telefone"' in html


def test_salvar_sem_config_chave_mostra_aviso_e_nao_grava(
    client_autenticado, session, tenant, monkeypatch
):
    atualizar(session, tenant.id, Alteracao(whatsapp_phone_number_id="111"))
    session.commit()
    monkeypatch.setattr(settings, "config_chave", "")
    r = client_autenticado.post(
        WA, data={"whatsapp_phone_number_id": "222", "whatsapp_token": "EAAx"}
    )
    assert r.status_code == 200 and "CONFIG_CHAVE" in r.text
    session.expire_all()
    assert obter(session, tenant.id).whatsapp_phone_number_id == "111"


def test_pagina_sem_config_chave_com_segredo_guardado(
    client_autenticado, session, tenant, monkeypatch
):
    _configurar(session, tenant)
    monkeypatch.setattr(settings, "config_chave", "")
    r = client_autenticado.get(WA)
    assert r.status_code == 200 and "ilegível" in r.text


def test_chave_trocada_nao_quebra_pagina(client_autenticado, session, tenant, monkeypatch):
    _configurar(session, tenant)
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    r = client_autenticado.get(WA)
    assert r.status_code == 200 and "ilegível" in r.text


def test_testar_conexao_ok(client_autenticado, session, tenant):
    _configurar(session, tenant)
    vistos = []

    def handler(req):
        vistos.append(req)
        return httpx.Response(
            200, json={"display_phone_number": "+55 19 99999-0000", "verified_name": "Loja"}
        )

    _meta(handler)
    r = client_autenticado.post(URL + "/testar")
    assert r.status_code == 200
    assert "Conectado: Loja (+55 19 99999-0000)" in r.text
    assert 'aria-current="page"' in r.text and 'name="whatsapp_waba_id"' in r.text
    assert vistos[0].url.path == "/v23.0/111"
    assert "EAAsegredo123" not in r.text


def test_testar_com_id_da_conta_no_lugar_do_numero(client_autenticado, session, tenant):
    _configurar(session, tenant)
    # a Meta aceita o ID da WABA, mas devolve campos de conta, não de número
    _meta(lambda req: httpx.Response(200, json={"id": "111", "name": "Conta", "timezone_id": "1"}))
    r = client_autenticado.post(URL + "/testar")
    assert r.status_code == 200
    assert "Conectado" not in r.text
    assert "não é de um número de telefone" in r.text


def test_testar_conexao_erro_da_meta(client_autenticado, session, tenant):
    _configurar(session, tenant)
    _meta(lambda req: httpx.Response(401, json={"error": {"code": 190}}))
    r = client_autenticado.post(URL + "/testar")
    assert r.status_code == 200 and "Token da Meta inválido ou vencido" in r.text


def test_testar_sem_configuracao(client_autenticado):
    r = client_autenticado.post(URL + "/testar")
    assert r.status_code == 200 and "WhatsApp não configurado" in r.text


def test_ativar_recebimento(client_autenticado, session, tenant):
    _configurar(session, tenant)
    vistos = []

    def handler(req):
        vistos.append(req)
        return httpx.Response(200, json={"success": True})

    _meta(handler)
    r = client_autenticado.post(URL + "/ativar")
    assert "Recebimento ativado" in r.text
    assert vistos[0].method == "POST"
    assert vistos[0].url.path == "/v23.0/222/subscribed_apps"


def test_ativar_sem_waba_id(client_autenticado, session, tenant):
    atualizar(session, tenant.id, Alteracao(whatsapp_token="EAA1", whatsapp_phone_number_id="111"))
    session.commit()
    r = client_autenticado.post(URL + "/ativar")
    assert r.status_code == 200 and "WABA" in r.text


def test_ativar_erro_da_meta(client_autenticado, session, tenant):
    _configurar(session, tenant)
    _meta(lambda req: httpx.Response(400, json={"error": {"code": 100}}))
    r = client_autenticado.post(URL + "/ativar")
    assert "ID do número ou da conta inválido" in r.text


def test_bloco_meta_tem_url_e_verify_token(client_autenticado, session, tenant, monkeypatch):
    monkeypatch.setattr(settings, "n8n_webhook_url", "https://n8n.exemplo.com/")
    verify = obter(session, tenant.id).whatsapp_verify_token
    html = client_autenticado.get(WA).text
    assert "https://n8n.exemplo.com/webhook/whatsapp" in html
    assert verify in html
    assert html.count("Copiar") >= 2


# ---- CSRF: Origin/Referer de outro site ----

def test_post_com_origin_de_outro_site_da_403(client_autenticado, session, tenant):
    _configurar(session, tenant)
    r = client_autenticado.post(
        NEG, data={"negocio_nome": "Hack"}, headers={"Origin": "https://evil.example"}
    )
    assert r.status_code == 403
    session.expire_all()
    assert obter(session, tenant.id).negocio_nome != "Hack"
    rotas = (
        URL + "/testar", URL + "/ativar", URL + "/testar-ia", "/painel/conversas/1/devolver-bot",
        INFO, INFO + "/organizar", INFO + "/publicar", INFO + "/nos/1", WA, IA,
    )
    for rota in rotas:
        r = client_autenticado.post(rota, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403, rota


def test_post_com_referer_de_outro_site_da_403(client):
    r = client.post(NEG, data={}, headers={"Referer": "https://evil.example/x"})
    assert r.status_code == 403


def test_post_com_origin_null_da_403(client):
    assert client.post(NEG, data={}, headers={"Origin": "null"}).status_code == 403


def test_post_com_origin_do_proprio_painel_passa(client_autenticado):
    for origem in ("http://testserver", "http://localhost:8000"):
        r = client_autenticado.post(
            NEG,
            data={"negocio_nome": "Loja"},
            headers={"Origin": origem},
            follow_redirects=False,
        )
        assert r.status_code == 303, origem


def test_get_com_origin_de_fora_nao_e_barrado(client_autenticado):
    r = client_autenticado.get(NEG, headers={"Origin": "https://evil.example"})
    assert r.status_code == 200


# ---- validação dos campos ----

def test_token_colado_no_campo_de_id_e_rejeitado(client_autenticado, session, tenant):
    atualizar(session, tenant.id, Alteracao(whatsapp_waba_id="777", whatsapp_phone_number_id="111"))
    session.commit()
    r = client_autenticado.post(
        WA,
        data={"whatsapp_waba_id": "888", "whatsapp_phone_number_id": "EAAG" + "x" * 150},
    )
    assert r.status_code == 200 and 'role="alert"' in r.text
    assert 'value="888"' in r.text  # valor digitado (não secreto) preservado
    session.expire_all()
    cfg = obter(session, tenant.id)
    assert cfg.whatsapp_waba_id == "777" and cfg.whatsapp_phone_number_id == "111"


@pytest.mark.parametrize(
    ("rota", "campos"),
    [
        (NEG, {"negocio_nome": "   "}),
        (NEG, {"negocio_nome": "x" * 121}),
        (NEG, {"atendente_telefone": "123"}),
        (NEG, {"atendente_telefone": "+55 (11) 9999"}),
        (NEG, {"atendente_telefone": "1" * 16}),
        (WA, {"whatsapp_waba_id": "abc"}),
        (WA, {"whatsapp_phone_number_id": "1" * 41}),
    ],
)
def test_campos_invalidos_nao_gravam(client_autenticado, session, tenant, rota, campos):
    atualizar(session, tenant.id, Alteracao(negocio_nome="Antigo"))
    session.commit()
    r = client_autenticado.post(rota, data=campos)
    assert r.status_code == 200 and 'role="alert"' in r.text
    session.expire_all()
    cfg = obter(session, tenant.id)
    assert cfg.negocio_nome == "Antigo" and not cfg.atendente_telefone and not cfg.whatsapp_waba_id


def test_campos_vazios_ou_validos_passam(client_autenticado, session):
    r = client_autenticado.post(
        NEG,
        data={"negocio_nome": "Loja", "atendente_telefone": "5511988880000"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    r = client_autenticado.post(
        WA,
        data={"whatsapp_phone_number_id": "", "whatsapp_waba_id": "123"},
        follow_redirects=False,
    )
    assert r.status_code == 303


def test_inputs_tem_maxlength(client_autenticado):
    assert client_autenticado.get(NEG).text.count("maxlength=") >= 2
    assert client_autenticado.get(WA).text.count("maxlength=") >= 2


# ---- avisos ----

def test_aviso_quando_api_token_vazio(client_autenticado):
    assert "API_TOKEN" in client_autenticado.get(WA).text


def test_sem_aviso_com_api_token(client_autenticado, monkeypatch):
    monkeypatch.setattr(settings, "api_token", "t")
    assert "Defina API_TOKEN" not in client_autenticado.get(WA).text


def test_segredo_ilegivel_mostra_banner(client_autenticado, session, tenant, monkeypatch):
    _configurar(session, tenant)
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    r = client_autenticado.get(WA)
    assert "Token/segredo ilegível: a CONFIG_CHAVE mudou ou está vazia. Cole-os de novo." in r.text


def test_sem_segredo_nao_mostra_banner_de_ilegivel(client_autenticado):
    assert "Token/segredo ilegível" not in client_autenticado.get(WA).text


# ---- IA do assinante ----

def _ia(session, tenant, **kw):
    base = {
        "llm_provedor": "anthropic",
        "llm_modelo": "claude-haiku-5-5",
        "llm_chave": "sk-ant-segredo9876",
    }
    atualizar(session, tenant.id, Alteracao(**{**base, **kw}))
    session.commit()


def test_salvar_ia_cifra_chave_e_nao_mostra_no_html(client_autenticado, session, tenant):
    r = client_autenticado.post(
        IA,
        data={
            "llm_provedor": "anthropic",
            "llm_modelo": "claude-haiku-5-5",
            "llm_chave": "sk-ant-segredo9876",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    session.expire_all()
    cfg = obter(session, tenant.id)
    assert cfg.llm_provedor == "anthropic" and cfg.llm_modelo == "claude-haiku-5-5"
    assert "sk-ant-segredo9876" not in cfg.llm_chave_cifrada
    assert llm_chave(cfg) == "sk-ant-segredo9876"
    html = client_autenticado.get(IA).text
    assert "…9876" in html and "sk-ant-segredo9876" not in html
    assert 'value="claude-haiku-5-5"' in html
    assert "<option value=\"anthropic\" selected" in html


def test_salvar_ia_sem_chave_mantem_a_atual(client_autenticado, session, tenant):
    _ia(session, tenant)
    r = client_autenticado.post(
        IA,
        data={"llm_provedor": "anthropic", "llm_modelo": "outro", "llm_chave": ""},
        follow_redirects=False,
    )
    assert r.status_code == 303
    session.expire_all()
    cfg = obter(session, tenant.id)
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
def test_ia_invalida_da_erro_e_nao_grava(client_autenticado, session, tenant, campos):
    atualizar(session, tenant.id, Alteracao(negocio_nome="Antigo"))
    session.commit()
    r = client_autenticado.post(IA, data={"llm_chave": "sk-nao-grava", **campos})
    assert r.status_code == 200 and 'role="alert"' in r.text
    assert "sk-nao-grava" not in r.text
    session.expire_all()
    cfg = obter(session, tenant.id)
    assert not cfg.llm_provedor and not cfg.llm_chave_cifrada


def test_ia_vazia_e_modelo_valido_passam(client_autenticado):
    r = client_autenticado.post(IA, data={"llm_provedor": "", "llm_modelo": ""}, follow_redirects=False)
    assert r.status_code == 303
    r = client_autenticado.post(IA, data={"llm_provedor": "groq", "llm_modelo": "llama-3.1-8b-instant"}, follow_redirects=False)
    assert r.status_code == 303
    r = client_autenticado.post(IA, data={"llm_provedor": "openai", "llm_modelo": "ft:gpt-4o:org/x_1.2"}, follow_redirects=False)
    assert r.status_code == 303


def test_pagina_tem_secao_ia_com_ajuda(client_autenticado):
    html = client_autenticado.get(IA).text
    assert "Inteligência artificial" in html
    for rotulo in ("OpenAI", "Anthropic (Claude)", "Google Gemini", "Groq"):
        assert rotulo in html
    for trecho in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5",
                   "platform.openai.com", "console.anthropic.com", "aistudio.google.com",
                   "console.groq.com", "Testar IA"):
        assert trecho in html


def test_testar_ia_ok(client_autenticado, session, tenant, fake_llm):
    _ia(session, tenant)
    r = client_autenticado.post(URL + "/testar-ia")
    assert r.status_code == 200 and "IA respondendo (modelo claude-haiku-5-5)" in r.text
    assert 'name="llm_modelo"' in r.text  # volta para a aba IA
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
def test_testar_ia_erro_em_portugues_sem_ecoar_chave(
    client_autenticado, session, tenant, fake_llm, erro, esperado
):
    _ia(session, tenant)
    fake_llm.__init__([LLMError(erro + " sk-ant-segredo9876")])
    r = client_autenticado.post(URL + "/testar-ia")
    assert r.status_code == 200 and esperado in r.text
    assert "sk-ant-segredo9876" not in r.text and "IA respondendo" not in r.text


def test_testar_ia_nao_configurada(client_autenticado, session, fake_llm):
    fake_llm.__init__([IaNaoConfiguradaError()])
    r = client_autenticado.post(URL + "/testar-ia")
    assert "IA não configurada: escolha o provedor" in r.text


def test_trocar_provedor_sem_nova_chave_nao_grava(client_autenticado, session, tenant):
    _ia(session, tenant)
    r = client_autenticado.post(
        IA,
        data={"llm_provedor": "openai", "llm_modelo": "gpt-x", "llm_chave": ""},
        follow_redirects=False,
    )
    assert r.status_code == 200 and "Informe a chave de API do novo provedor." in r.text
    session.expire_all()
    cfg = obter(session, tenant.id)
    assert (cfg.llm_provedor, cfg.llm_modelo) == ("anthropic", "claude-haiku-5-5")
    assert llm_chave(cfg) == "sk-ant-segredo9876"


def test_consumo_do_mes(client_autenticado, session, tenant):
    from datetime import UTC, datetime, timedelta

    from app.models import Cliente, Conversa, Mensagem
    from app.models.mensagem import Direcao, Origem

    cli = Cliente(telefone="5511999990000", tenant_id=tenant.id)
    session.add(cli)
    session.flush()
    conv = Conversa(cliente_id=cli.id, tenant_id=tenant.id)
    session.add(conv)
    session.flush()
    agora = datetime.now(UTC)
    inicio_mes = agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    def bot(entrada, saida, cache, quando):
        session.add(
            Mensagem(
                tenant_id=tenant.id, conversa_id=conv.id, direcao=Direcao.saida,
                origem=Origem.bot, texto="x",
                tokens_entrada=entrada, tokens_saida=saida, tokens_cache=cache, criado_em=quando,
            )
        )

    bot(1200, 300, 4000, agora)
    bot(800, 200, 1000, inicio_mes)
    bot(None, None, None, agora)  # transferência sem IA
    bot(99999, 99999, 99999, inicio_mes - timedelta(seconds=1))  # mês passado
    session.commit()

    html = client_autenticado.get(IA).text
    assert "Consumo do mês" in html
    assert "2.000 tokens de entrada" in html
    assert "500 de saída" in html and "5.000 lidos do cache" in html
    assert "99.999" not in html and "199.998" not in html
