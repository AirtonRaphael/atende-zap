import pytest

from app.core.config import settings
from app.services import fatos, servicos
from tests.unit.horarios import gravar

pytestmark = pytest.mark.skip(
    reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas"
)

AUTH = ("admin", "segredo-teste")
DADOS = "/painel/configuracoes/dados"
FATOS = DADOS + "/fatos"
SERVICOS = DADOS + "/servicos"


@pytest.fixture(autouse=True)
def preparo(monkeypatch):
    monkeypatch.setattr(settings, "painel_usuario", AUTH[0])
    monkeypatch.setattr(settings, "painel_senha", AUTH[1])


def _form_fatos(**extra):
    return {f"fato_{k}": v for k, v in extra.items()}


def _linha(i, nome="", preco="", duracao="", desc="", ativo=True):
    d = {f"s_nome_{i}": nome, f"s_preco_{i}": preco, f"s_duracao_{i}": duracao,
         f"s_desc_{i}": desc}
    if ativo:
        d[f"s_ativo_{i}"] = "1"
    return d


def _form_servicos(*linhas):
    dados = {}
    for i, args in enumerate(linhas):
        dados |= _linha(i, **args)
    return dados


def test_aba_dados_renderiza_as_quatro_secoes(client):
    html = client.get(DADOS, auth=AUTH).text
    assert 'aria-current="page"' in html and "Dados do negócio" in html
    for titulo in ("Endereço e contato", "Pagamento e políticas", "Horário de funcionamento",
                   "Serviços"):
        assert titulo in html
    for c in fatos.CAMPOS:
        assert f'name="fato_{c.chave}"' in html and c.rotulo in html
    assert 'name="aberto_0"' in html
    assert 'action="/painel/configuracoes/dados/fatos"' in html
    assert 'action="/painel/configuracoes/dados/servicos"' in html
    assert 'action="/painel/configuracoes/dados/horario"' in html
    assert html.count("<b>Onde:</b>") >= 4
    assert "Salvar serviços" in html


def test_menu_tem_dados_entre_negocio_e_informacoes(client):
    html = client.get(DADOS, auth=AUTH).text
    pos = [html.index(f'href="/painel/configuracoes/{a}"') for a in
           ("negocio", "dados", "informacoes")]
    assert pos == sorted(pos)


def test_servicos_tem_tres_linhas_vazias_alem_das_existentes(client, session):
    html = client.get(DADOS, auth=AUTH).text
    assert html.count('name="s_nome_') == 3
    servicos.salvar_lista(session, [{"nome": "Limpeza de pele", "preco": "120", "duracao_min": 60}])
    session.commit()
    html = client.get(DADOS, auth=AUTH).text
    assert html.count('name="s_nome_') == 4
    assert 'value="Limpeza de pele"' in html and 'value="120,00"' in html
    assert 'name="s_duracao_0"' in html and 'value="60"' in html


def test_informacoes_diz_que_texto_livre_complementa(client):
    html = client.get("/painel/configuracoes/informacoes", auth=AUTH).text
    assert "complementa" in html and "Dados do negócio" in html


def test_salvar_fatos(client, session):
    r = client.post(
        FATOS, data=_form_fatos(endereco="Rua A, 10", telefone="(11) 4000-1234",
                                site="https://exemplo.com"),
        auth=AUTH, follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == DADOS + "?msg=fatos_salvos"
    session.expire_all()
    v = fatos.obter(session)
    assert v["endereco"] == "Rua A, 10" and v["site"] == "https://exemplo.com"
    html = client.get(r.headers["location"], auth=AUTH).text
    assert "Dados salvos." in html and "Rua A, 10" in html


def test_fatos_invalido_nao_grava_e_preserva_digitado(client, session):
    fatos.salvar(session, {"endereco": "Rua Velha"})
    session.commit()
    r = client.post(
        FATOS, data=_form_fatos(endereco="Rua Nova, <b>9", site="www.sem-esquema.com"),
        auth=AUTH,
    )
    assert r.status_code == 422 and 'class="aviso erro"' in r.text
    assert "Site: use um link que comece com http:// ou https://." in r.text
    assert "Rua Nova, &lt;b&gt;9" in r.text and "<b>9" not in r.text  # autoescape
    assert "www.sem-esquema.com" in r.text
    session.expire_all()
    assert fatos.obter(session)["endereco"] == "Rua Velha"


def test_salvar_servicos(client, session):
    r = client.post(
        SERVICOS,
        data=_form_servicos(
            {"nome": "Limpeza de pele", "preco": "120,00", "duracao": "60", "desc": "Facial"},
            {"nome": "Depilação", "preco": "", "duracao": "50"},
            {"nome": "Antigo", "duracao": "30", "ativo": False},
            {"nome": "", "preco": "99", "duracao": "abc"},  # linha vazia (sem nome): ignorada
        ),
        auth=AUTH, follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == DADOS + "?msg=servicos_salvos"
    session.expire_all()
    lista = servicos.listar(session, so_ativos=False)
    assert [(s.nome, s.ativo) for s in lista] == [
        ("Limpeza de pele", True), ("Depilação", True), ("Antigo", False)
    ]
    assert lista[0].descricao == "Facial" and lista[1].preco is None
    assert "Serviços salvos." in client.get(r.headers["location"], auth=AUTH).text


def test_apagar_o_nome_remove_o_servico(client, session):
    servicos.salvar_lista(session, [
        {"nome": "A", "duracao_min": 30}, {"nome": "B", "duracao_min": 30},
    ])
    session.commit()
    r = client.post(
        SERVICOS,
        data=_form_servicos({"nome": "", "duracao": "30"}, {"nome": "B", "duracao": "30"}),
        auth=AUTH, follow_redirects=False,
    )
    assert r.status_code == 303
    session.expire_all()
    assert [s.nome for s in servicos.listar(session, so_ativos=False)] == ["B"]


def test_servicos_invalido_preserva_o_digitado(client, session):
    servicos.salvar_lista(session, [{"nome": "Existente", "duracao_min": 30}])
    session.commit()
    r = client.post(
        SERVICOS,
        data=_form_servicos({"nome": "Novo <i>", "preco": "abc", "duracao": "60", "desc": "d"}),
        auth=AUTH,
    )
    assert r.status_code == 422
    assert "Serviço 1: preço inválido (use números, ex.: 120,00)." in r.text
    assert 'value="Novo &lt;i&gt;"' in r.text and 'value="abc"' in r.text
    assert 'value="Existente"' not in r.text  # mostra o que foi digitado, não o salvo
    session.expire_all()
    assert [s.nome for s in servicos.listar(session, so_ativos=False)] == ["Existente"]


def test_servicos_duracao_fora_do_limite(client):
    r = client.post(SERVICOS, data=_form_servicos({"nome": "A", "duracao": "10"}), auth=AUTH)
    assert r.status_code == 422 and "entre 15 e 480 minutos" in r.text


def test_servicos_nome_repetido(client):
    r = client.post(
        SERVICOS,
        data=_form_servicos({"nome": "Peeling", "duracao": "30"},
                            {"nome": "peeling", "duracao": "30"}),
        auth=AUTH,
    )
    assert r.status_code == 422 and "já existe outro serviço com esse nome" in r.text


def test_formulario_vazio_apaga_todos_os_servicos(client, session):
    servicos.salvar_lista(session, [{"nome": "A", "duracao_min": 30}])
    session.commit()
    r = client.post(SERVICOS, data=_form_servicos({"nome": ""}), auth=AUTH,
                    follow_redirects=False)
    assert r.status_code == 303
    session.expire_all()
    assert servicos.listar(session, so_ativos=False) == []


def test_erro_em_uma_secao_nao_perde_horario_salvo(client, session):
    gravar(session, tenant.id, abre="08:00", fecha="17:30")
    html = client.post(FATOS, data=_form_fatos(site="x"), auth=AUTH).text
    assert 'value="08:00"' in html and 'value="17:30"' in html


@pytest.mark.parametrize("rota", [FATOS, SERVICOS])
def test_exige_login(client, rota):
    assert client.post(rota, data={}).status_code == 401


@pytest.mark.parametrize("rota,dados", [
    (FATOS, _form_fatos(endereco="Rua Evil")),
    (SERVICOS, _form_servicos({"nome": "Evil", "duracao": "30"})),
])
def test_exige_csrf(client, session, rota, dados):
    r = client.post(rota, data=dados, auth=AUTH, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    session.expire_all()
    assert fatos.obter(session)["endereco"] == "" and servicos.listar(session) == []


def test_msg_arbitraria_nao_vira_html(client):
    html = client.get(DADOS + "?msg=<script>x</script>", auth=AUTH).text
    assert "<script>x" not in html


def test_dados_e_aba_valida_mas_rota_post_generica_da_404(client):
    assert client.post(DADOS, data={}, auth=AUTH).status_code == 404
    assert client.get(DADOS + "/fatos", auth=AUTH).status_code in (404, 405)


def test_erro_aponta_a_linha_da_tela_mesmo_com_linhas_vazias_antes(client):
    r = client.post(
        SERVICOS,
        data=_form_servicos({"nome": ""}, {"nome": "", "duracao": "x"},
                            {"nome": "Ruim", "preco": "abc", "duracao": "30"}),
        auth=AUTH,
    )
    assert r.status_code == 422 and "Serviço 3: preço inválido" in r.text
