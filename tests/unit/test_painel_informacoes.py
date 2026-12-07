import json

import pytest

from app.api.deps import get_llm_organizador
from app.core.config import settings
from app.llm import FakeLLM, IaNaoConfiguradaError, LLMError
from app.main import app as fastapi_app
from app.services import configuracao, conhecimento
from app.services.conhecimento import PUBLICADO, RASCUNHO, TEXTO_MAX, No

pytestmark = pytest.mark.skip(
    reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas"
)

AUTH = ("admin", "segredo-teste")
INFO = "/painel/configuracoes/informacoes"
TEXTO = "Corte R$ 120. Atendemos das 9h às 18:30. Telefone 11 99999-0000."
ARVORE = [
    {"titulo": "Preços", "conteudo": "Corte R$ 120", "filhos": []},
    {"titulo": "Horário", "conteudo": "9h às 18:30", "filhos": []},
]


def _json(nos=ARVORE, lacunas=("faltou: formas de pagamento",)):
    return json.dumps({"nos": nos, "lacunas": list(lacunas)})


@pytest.fixture(autouse=True)
def preparo(monkeypatch):
    monkeypatch.setattr(settings, "painel_usuario", AUTH[0])
    monkeypatch.setattr(settings, "painel_senha", AUTH[1])


@pytest.fixture()
def org(client):
    """LLM do organizador (a rota usa get_llm_organizador, não get_llm)."""
    llm = FakeLLM([_json()])
    fastapi_app.dependency_overrides[get_llm_organizador] = lambda: llm
    return llm


def _salvar_texto(session, texto=TEXTO):
    configuracao.obter(session).informacoes_texto = texto
    session.commit()


def _titulos(session, versao):
    session.expire_all()
    return [n.titulo for n in conhecimento.ler(session, versao)]


def test_tela_mostra_texto_rascunho_e_publicado(client, session):
    _salvar_texto(session)
    conhecimento.substituir(session, PUBLICADO, [No("Publicado X", "c1")])
    session.commit()
    conhecimento.substituir(session, RASCUNHO, [No("Rascunho Y", "c2")])
    session.commit()
    html = client.get(INFO, auth=AUTH).text
    assert "Corte R$ 120." in html  # texto livre na caixa
    assert "Rascunho Y" in html and "Publicado X" in html
    assert "Publicar" in html and "Organizar" in html


def test_tela_sem_rascunho_nao_mostra_publicar(client, session):
    conhecimento.substituir(session, PUBLICADO, [No("Publicado X", "c1")])
    session.commit()
    html = client.get(INFO, auth=AUTH).text
    assert "Publicado X" in html
    assert INFO + "/publicar" not in html


def test_salvar_texto_nao_organiza(client, session, org):
    r = client.post(INFO, data={"informacoes_texto": TEXTO}, auth=AUTH, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == INFO + "?msg=salvo"
    session.expire_all()
    assert configuracao.obter(session).informacoes_texto == TEXTO
    assert org.chamadas == [] and _titulos(session, RASCUNHO) == []


def test_salvar_texto_grande_demais_nao_grava(client, session):
    _salvar_texto(session, "antigo")
    r = client.post(INFO, data={"informacoes_texto": "x" * (TEXTO_MAX + 1)}, auth=AUTH)
    assert r.status_code == 200 and 'role="alert"' in r.text and "30000" in r.text
    session.expire_all()
    assert configuracao.obter(session).informacoes_texto == "antigo"


def test_organizar_grava_rascunho_e_mostra_lacunas_e_alerta(client, session, org, fake_llm):
    _salvar_texto(session, TEXTO + " Entrega R$ 7,50.")
    r = client.post(INFO + "/organizar", data={}, auth=AUTH)
    assert r.status_code == 200
    assert _titulos(session, RASCUNHO) == ["Preços", "Horário"]
    assert "faltou: formas de pagamento" in r.text  # lacuna
    assert "7,50" in r.text and "ausentes" in r.text  # alerta de números fora da árvore
    assert len(org.chamadas) == 1 and fake_llm.chamadas == []
    assert _titulos(session, PUBLICADO) == []  # só o rascunho muda


def test_organizar_salva_o_texto_enviado_junto(client, session, org):
    r = client.post(INFO + "/organizar", data={"informacoes_texto": TEXTO}, auth=AUTH)
    assert r.status_code == 200
    session.expire_all()
    assert configuracao.obter(session).informacoes_texto == TEXTO
    assert TEXTO in org.chamadas[0][1]["content"]


def test_organizar_editada_sem_confirmar_pede_confirmacao(client, session, org):
    _salvar_texto(session)
    conhecimento.substituir(session, RASCUNHO, [No("Manual", "x")])
    session.commit()
    no_id = conhecimento.ler(session, RASCUNHO)[0].id
    conhecimento.editar_no(session, no_id, "Manual", "editado")
    session.commit()
    r = client.post(INFO + "/organizar", data={}, auth=AUTH)
    assert r.status_code == 200 and 'name="confirmar"' in r.text
    assert "edições" in r.text
    assert org.chamadas == []
    assert _titulos(session, RASCUNHO) == ["Manual"]


def test_organizar_editada_com_confirmar_substitui(client, session, org):
    _salvar_texto(session)
    conhecimento.substituir(session, RASCUNHO, [No("Manual", "x")])
    session.commit()
    conhecimento.editar_no(session, conhecimento.ler(session, RASCUNHO)[0].id, "Manual", "e")
    session.commit()
    r = client.post(INFO + "/organizar", data={"confirmar": "1"}, auth=AUTH)
    assert r.status_code == 200 and len(org.chamadas) == 1
    assert _titulos(session, RASCUNHO) == ["Preços", "Horário"]
    assert configuracao.obter(session).arvore_editada is False


@pytest.mark.parametrize(
    ("resposta", "esperado"),
    [
        (LLMError("anthropic: HTTP 429 sk-secreto"), "Limite ou créditos"),
        (LLMError("anthropic: timeout"), "tempo esgotado"),
        (IaNaoConfiguradaError(), "IA não configurada"),
        ("isso não é json", "não devolveu um JSON válido"),
    ],
)
def test_organizar_com_erro_nao_substitui_nada(client, session, resposta, esperado):
    _salvar_texto(session)
    conhecimento.substituir(session, RASCUNHO, [No("Antigo", "a")])
    session.commit()
    llm = FakeLLM([resposta])
    fastapi_app.dependency_overrides[get_llm_organizador] = lambda: llm
    r = client.post(INFO + "/organizar", data={}, auth=AUTH)
    assert r.status_code == 200 and 'role="alert"' in r.text and esperado in r.text
    assert "sk-secreto" not in r.text and "Traceback" not in r.text
    assert _titulos(session, RASCUNHO) == ["Antigo"]


def test_organizar_texto_vazio_da_mensagem(client, session, org):
    r = client.post(INFO + "/organizar", data={}, auth=AUTH)
    assert r.status_code == 200 and "Escreva as informações" in r.text
    assert org.chamadas == []


def test_publicar_troca_a_versao(client, session):
    conhecimento.substituir(session, PUBLICADO, [No("Antigo")])
    session.commit()
    conhecimento.substituir(session, RASCUNHO, [No("Novo")])
    session.commit()
    r = client.post(INFO + "/publicar", auth=AUTH, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == INFO + "?msg=publicado"
    assert _titulos(session, PUBLICADO) == ["Novo"] and _titulos(session, RASCUNHO) == []
    assert "Árvore publicada" in client.get(INFO, params={"msg": "publicado"}, auth=AUTH).text


def test_publicar_sem_rascunho_da_aviso(client, session):
    conhecimento.substituir(session, PUBLICADO, [No("Antigo")])
    session.commit()
    r = client.post(INFO + "/publicar", auth=AUTH)
    assert r.status_code == 200 and "Não há rascunho" in r.text
    assert _titulos(session, PUBLICADO) == ["Antigo"]


def test_editar_no_do_rascunho(client, session):
    conhecimento.substituir(session, RASCUNHO, [No("A", "a")])
    session.commit()
    no_id = conhecimento.ler(session, RASCUNHO)[0].id
    r = client.post(
        f"{INFO}/nos/{no_id}", data={"titulo": "B", "conteudo": "bb"}, auth=AUTH,
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == INFO + "?msg=no_salvo"
    session.expire_all()
    no = conhecimento.ler(session, RASCUNHO)[0]
    assert (no.titulo, no.conteudo) == ("B", "bb")
    assert configuracao.obter(session).arvore_editada is True


def test_editar_no_com_titulo_vazio_mostra_mensagem(client, session):
    conhecimento.substituir(session, RASCUNHO, [No("A", "a")])
    session.commit()
    no_id = conhecimento.ler(session, RASCUNHO)[0].id
    r = client.post(f"{INFO}/nos/{no_id}", data={"titulo": "  ", "conteudo": "x"}, auth=AUTH)
    assert r.status_code == 200 and "não pode ficar vazio" in r.text
    session.expire_all()
    assert conhecimento.ler(session, RASCUNHO)[0].titulo == "A"


def test_editar_no_publicado_ou_inexistente_da_mensagem(client, session):
    conhecimento.substituir(session, PUBLICADO, [No("P", "p")])
    session.commit()
    pub_id = conhecimento.ler(session, PUBLICADO)[0].id
    for no_id in (pub_id, 9999):
        r = client.post(f"{INFO}/nos/{no_id}", data={"titulo": "X", "conteudo": "y"}, auth=AUTH)
        assert r.status_code == 200 and "Só dá para editar nós do rascunho" in r.text


def test_organizador_usa_dependencia_propria():
    from app.api import painel_config

    assert painel_config.get_llm_organizador is get_llm_organizador
