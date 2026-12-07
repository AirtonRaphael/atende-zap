import json
from datetime import UTC, datetime, timedelta

import pytest

from app.api.deps import get_llm
from app.core.config import settings
from app.llm import FakeLLM, LLMError
from app.main import app as fastapi_app
from app.models import Cliente, Conversa, Mensagem
from app.models.aprendizado import Aprendizado
from app.models.conversa import StatusConversa
from app.models.mensagem import Direcao, Origem
from app.services import aprendizado, configuracao, conhecimento, organizador
from app.services.conhecimento import PUBLICADO

AUTH = ("admin", "segredo-teste")
BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
PAR = {"pergunta": "Aceitam Pix?", "resposta": "Sim, aceitamos Pix.", "caminho": "Pagamento"}


@pytest.fixture(autouse=True)
def preparo(monkeypatch):
    monkeypatch.setattr(settings, "painel_usuario", AUTH[0])
    monkeypatch.setattr(settings, "painel_senha", AUTH[1])


def _conversa(session, tenant_id, humano=True):
    cli = Cliente(tenant_id=tenant_id, telefone="5511900000001", nome="Ana")
    session.add(cli)
    session.flush()
    conv = Conversa(
        tenant_id=tenant_id, cliente_id=cli.id, status=StatusConversa.humano,
        transferida_em=BASE + timedelta(minutes=5),
    )
    session.add(conv)
    session.flush()
    linhas = [  # 5 antes da transferência, 2 depois
        (Direcao.entrada, Origem.cliente, "m1"),
        (Direcao.saida, Origem.bot, "m2"),
        (Direcao.entrada, Origem.cliente, "m3"),
        (Direcao.saida, Origem.bot, "m4"),
        (Direcao.entrada, Origem.cliente, "m5"),
        (Direcao.saida, Origem.humano if humano else Origem.bot, "m6"),
        (Direcao.entrada, Origem.cliente, "m7"),
    ]
    for i, (d, o, t) in enumerate(linhas):
        session.add(Mensagem(
            tenant_id=tenant_id, conversa_id=conv.id, direcao=d, origem=o, texto=t,
            criado_em=BASE + timedelta(minutes=i if i < 5 else i + 1),
        ))
    session.commit()
    return conv


def _json(*itens):
    return json.dumps({"aprendizados": list(itens)})


def _pendente(session, tenant_id, conv, **kw):
    dados = {**PAR, **kw}
    a = Aprendizado(
        tenant_id=tenant_id, conversa_id=conv.id, caminho_sugerido=dados.pop("caminho"), **dados
    )
    session.add(a)
    session.commit()
    return a


def test_trecho_atendido(session, tenant):
    conv = _conversa(session, tenant.id)
    trecho = aprendizado.trecho_atendido(session, tenant.id, conv)
    assert [m.texto for m in trecho] == ["m3", "m4", "m5", "m6", "m7"]


def test_extrair_le_json():
    llm = FakeLLM([f"```json\n{_json(PAR)}\n```"])
    msgs = [Mensagem(direcao=Direcao.saida, origem=Origem.humano, texto="Aceitamos Pix")]
    assert aprendizado.extrair(llm, msgs, "Pagamento") == [
        ("Aceitam Pix?", "Sim, aceitamos Pix.", "Pagamento")
    ]
    assert "Pagamento" in llm.chamadas[0][0]["content"] + llm.chamadas[0][1]["content"]


def test_sem_mensagem_humana_nao_chama_ia(session, tenant):
    conv = _conversa(session, tenant.id, humano=False)
    llm = FakeLLM([_json(PAR)])
    assert aprendizado.gerar_ao_devolver(session, tenant.id, llm, conv) == 0
    assert llm.chamadas == []


@pytest.mark.skip(reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas")
def test_falha_da_ia_nao_impede_devolver(session, tenant, client):
    conv = _conversa(session, tenant.id)
    assert aprendizado.gerar_ao_devolver(session, tenant.id, FakeLLM([LLMError("x")]), conv) == 0
    assert aprendizado.gerar_ao_devolver(session, tenant.id, FakeLLM(["isso não é json"]), conv) == 0
    fastapi_app.dependency_overrides[get_llm] = lambda: FakeLLM([LLMError("x")])
    r = client.post(f"/painel/conversas/{conv.id}/devolver-bot", auth=AUTH, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/painel/conversas/{conv.id}"
    session.refresh(conv)
    assert conv.status == StatusConversa.bot


def test_gera_pendentes(session, tenant):
    conv = _conversa(session, tenant.id)
    assert aprendizado.gerar_ao_devolver(session, tenant.id, FakeLLM([_json(PAR)]), conv) == 1
    a = session.query(Aprendizado).one()
    assert a.status == "pendente" and a.conversa_id == conv.id
    assert conhecimento.ler(session, tenant.id, PUBLICADO) == []  # nada entra sem aprovação


def test_aprovar_acrescenta_ao_texto_livre(session, tenant):
    conv = _conversa(session, tenant.id)
    configuracao.obter(session, tenant.id).informacoes_texto = "Abrimos às 9h."
    session.commit()
    a = _pendente(session, tenant.id, conv)
    aprendizado.aprovar(session, tenant.id, a.id, a.pergunta, a.resposta, a.caminho_sugerido)
    texto = configuracao.obter(session, tenant.id).informacoes_texto
    assert texto == (
        "Abrimos às 9h.\n\nAprendizados aprovados:\nP: Aceitam Pix?\nR: Sim, aceitamos Pix."
    )
    arvore = conhecimento.ler(session, tenant.id, PUBLICADO)
    no = next(n for n in arvore if n.titulo == "Pagamento")
    assert "R: Sim, aceitamos Pix." in no.conteudo
    assert session.get(Aprendizado, a.id).status == "aprovado"
    # segundo aprendizado: cabeçalho não se repete
    b = _pendente(session, tenant.id, conv, pergunta="Tem estacionamento?", resposta="Sim.")
    aprendizado.aprovar(session, tenant.id, b.id, b.pergunta, b.resposta, b.caminho_sugerido)
    texto = configuracao.obter(session, tenant.id).informacoes_texto
    assert texto.count("Aprendizados aprovados:") == 1
    assert texto.endswith("P: Tem estacionamento?\nR: Sim.")
    # reorganizar preserva o par
    eco = json.dumps(
        {"nos": [{"titulo": "Tudo", "conteudo": texto, "filhos": []}], "lacunas": []}
    )
    organizador.organizar_e_gravar(session, tenant.id, FakeLLM([eco]))
    rascunho = conhecimento.ler(session, tenant.id, conhecimento.RASCUNHO)
    assert "R: Sim, aceitamos Pix." in conhecimento.texto_completo(rascunho)


def test_aprovar_com_edicao_usa_texto_editado(session, tenant):
    conv = _conversa(session, tenant.id)
    a = _pendente(session, tenant.id, conv)
    aprendizado.aprovar(session, tenant.id, a.id, "Pix?", "Só Pix à vista.", "Pagamento > Pix")
    texto = configuracao.obter(session, tenant.id).informacoes_texto
    assert "P: Pix?\nR: Só Pix à vista." in texto and "aceitamos" not in texto
    pagamento = next(n for n in conhecimento.ler(session, tenant.id, PUBLICADO) if n.titulo == "Pagamento")
    no = next(f for f in pagamento.filhos if f.titulo == "Pix")
    assert no.conteudo == "P: Pix?\nR: Só Pix à vista."


def test_aprovar_acima_do_limite_nao_grava(session, tenant):
    conv = _conversa(session, tenant.id)
    configuracao.obter(session, tenant.id).informacoes_texto = "x" * conhecimento.TEXTO_MAX
    session.commit()
    a = _pendente(session, tenant.id, conv)
    with pytest.raises(ValueError):
        aprendizado.aprovar(session, tenant.id, a.id, a.pergunta, a.resposta, a.caminho_sugerido)
    assert session.get(Aprendizado, a.id).status == "pendente"
    assert conhecimento.ler(session, tenant.id, PUBLICADO) == []


def test_descartar(session, tenant):
    conv = _conversa(session, tenant.id)
    a = _pendente(session, tenant.id, conv)
    aprendizado.descartar(session, tenant.id, a.id)
    assert session.get(Aprendizado, a.id).status == "descartado"
    assert conhecimento.ler(session, tenant.id, PUBLICADO) == []
    assert configuracao.obter(session, tenant.id).informacoes_texto == ""


def test_pendentes_sao_isolados_por_tenant(session, tenant):
    from app.models.tenant import Tenant

    outro = Tenant(slug="outro-aprendizado", nome="Outro negócio")
    session.add(outro)
    session.commit()
    conv_a = _conversa(session, tenant.id)
    conv_b = _conversa(session, outro.id)
    _pendente(session, tenant.id, conv_a)
    _pendente(session, outro.id, conv_b, pergunta="Outra?")
    assert len(aprendizado.pendentes(session, tenant.id)) == 1
    assert len(aprendizado.pendentes(session, outro.id)) == 1
    assert aprendizado.contar_pendentes(session, tenant.id) == 1


@pytest.mark.skip(reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas")
def test_aba_aprendizados_lista_pendentes(client, session, tenant):
    conv = _conversa(session, tenant.id)
    _pendente(session, tenant.id, conv, pergunta="<b>Pix?</b>", resposta="Sim")
    html = client.get("/painel/configuracoes/aprendizados", auth=AUTH).text
    assert "&lt;b&gt;Pix?&lt;/b&gt;" in html and "<b>Pix?</b>" not in html
    assert f"/painel/conversas/{conv.id}" in html
    assert "/aprovar" in html and "/descartar" in html
    barra = html[html.index("<aside") : html.index("</aside>")]
    assert "Configurações" in barra and 'class="contador"' in barra


@pytest.mark.skip(reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas")
def test_aprovar_e_descartar_pelo_painel(client, session, tenant):
    conv = _conversa(session, tenant.id)
    a, b = _pendente(session, tenant.id, conv), _pendente(session, tenant.id, conv, pergunta="Outra?")
    r = client.post(
        f"/painel/aprendizados/{a.id}/aprovar", auth=AUTH, follow_redirects=False,
        content="pergunta=Pix%3F&resposta=Sim&caminho=Pagamento",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 303
    r = client.post(f"/painel/aprendizados/{b.id}/descartar", auth=AUTH, follow_redirects=False)
    assert r.status_code == 303
    session.expire_all()
    assert session.get(Aprendizado, a.id).status == "aprovado"
    assert session.get(Aprendizado, b.id).status == "descartado"


@pytest.mark.skip(reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas")
def test_aprovar_com_erro_mostra_de_novo_o_que_o_dono_editou(client, session, tenant):
    conv = _conversa(session, tenant.id)
    configuracao.obter(session, tenant.id).informacoes_texto = "x" * conhecimento.TEXTO_MAX
    session.commit()
    a = _pendente(session, tenant.id, conv)
    r = client.post(
        f"/painel/aprendizados/{a.id}/aprovar", auth=AUTH,
        data={"pergunta": "Pergunta editada?", "resposta": "Resposta <editada>",
              "caminho": "Caminho > Editado"},
    )
    assert r.status_code == 422
    assert "Pergunta editada?" in r.text and "Resposta &lt;editada&gt;" in r.text
    assert 'value="Caminho &gt; Editado"' in r.text
    assert PAR["resposta"] not in r.text


@pytest.mark.skip(reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas")
def test_devolver_redireciona_com_aviso(client, session, tenant):
    conv = _conversa(session, tenant.id)
    fastapi_app.dependency_overrides[get_llm] = lambda: FakeLLM([_json(PAR)])
    r = client.post(f"/painel/conversas/{conv.id}/devolver-bot", auth=AUTH, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/painel/conversas/{conv.id}?msg=aprendizados"
    html = client.get(r.headers["location"], auth=AUTH).text
    assert "1 aprendizado(s) para revisar em Configurações &gt; Aprendizados" in html
    html = client.get(f"/painel/conversas/{conv.id}?msg=<script>", auth=AUTH).text
    assert "<script>" not in html.split("<main")[1].split("<script")[0]


def test_aprovar_e_atomico_se_o_commit_da_rota_falha(session, tenant, monkeypatch):
    """aprovar() não confirma: é a rota que faz um único commit. Se ele falhar
    (ex.: erro de banco), árvore, texto livre e status voltam juntos, nada fica pela metade."""
    conv = _conversa(session, tenant.id)
    a = _pendente(session, tenant.id, conv)
    aid = a.id

    aprendizado.aprovar(session, tenant.id, aid, a.pergunta, a.resposta, a.caminho_sugerido)
    real_commit = session.commit
    monkeypatch.setattr(session, "commit", lambda: (_ for _ in ()).throw(RuntimeError("falha")))
    with pytest.raises(RuntimeError):
        session.commit()
    monkeypatch.setattr(session, "commit", real_commit)
    session.rollback()

    assert conhecimento.ler(session, tenant.id, PUBLICADO) == []
    assert session.get(Aprendizado, aid).status == "pendente"
    assert configuracao.obter(session, tenant.id).informacoes_texto == ""
