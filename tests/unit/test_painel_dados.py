import pytest

from app.core.config import settings
from app.services import fatos, servicos
from tests.unit.horarios import gravar

AUTH = ("admin", "segredo-teste")
DADOS = "/painel/configuracoes/dados"
FATOS = DADOS + "/fatos"
SERVICOS = DADOS + "/servicos"


@pytest.fixture(autouse=True)
def preparo(tenant):
    pass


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


def test_aba_dados_renderiza_as_quatro_secoes(client_autenticado):
    html = client_autenticado.get(DADOS).text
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


def test_menu_tem_dados_entre_negocio_e_informacoes(client_autenticado):
    html = client_autenticado.get(DADOS).text
    pos = [html.index(f'href="/painel/configuracoes/{a}"') for a in
           ("negocio", "dados", "informacoes")]
    assert pos == sorted(pos)


def test_servicos_tem_tres_linhas_vazias_alem_das_existentes(client_autenticado, session, tenant):
    html = client_autenticado.get(DADOS).text
    assert html.count('name="s_nome_') == 3
    servicos.salvar_lista(
        session, tenant.id, [{"nome": "Limpeza de pele", "preco": "120", "duracao_min": 60}]
    )
    session.commit()
    html = client_autenticado.get(DADOS).text
    assert html.count('name="s_nome_') == 4
    assert 'value="Limpeza de pele"' in html and 'value="120,00"' in html
    assert 'name="s_duracao_0"' in html and 'value="60"' in html


def test_informacoes_diz_que_texto_livre_complementa(client_autenticado):
    html = client_autenticado.get("/painel/configuracoes/informacoes").text
    assert "complementa" in html and "Dados do negócio" in html


def test_salvar_fatos(client_autenticado, session, tenant):
    r = client_autenticado.post(
        FATOS, data=_form_fatos(endereco="Rua A, 10", telefone="(11) 4000-1234",
                                site="https://exemplo.com"), follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == DADOS + "?msg=fatos_salvos"
    session.expire_all()
    v = fatos.obter(session, tenant.id)
    assert v["endereco"] == "Rua A, 10" and v["site"] == "https://exemplo.com"
    html = client_autenticado.get(r.headers["location"]).text
    assert "Dados salvos." in html and "Rua A, 10" in html


def test_fatos_invalido_nao_grava_e_preserva_digitado(client_autenticado, session, tenant):
    fatos.salvar(session, tenant.id, {"endereco": "Rua Velha"})
    session.commit()
    r = client_autenticado.post(
        FATOS, data=_form_fatos(endereco="Rua Nova, <b>9", site="www.sem-esquema.com"),
    )
    assert r.status_code == 422 and 'class="aviso erro"' in r.text
    assert "Site: use um link que comece com http:// ou https://." in r.text
    assert "Rua Nova, &lt;b&gt;9" in r.text and "<b>9" not in r.text  # autoescape
    assert "www.sem-esquema.com" in r.text
    session.expire_all()
    assert fatos.obter(session, tenant.id)["endereco"] == "Rua Velha"


def test_salvar_servicos(client_autenticado, session, tenant):
    r = client_autenticado.post(
        SERVICOS,
        data=_form_servicos(
            {"nome": "Limpeza de pele", "preco": "120,00", "duracao": "60", "desc": "Facial"},
            {"nome": "Depilação", "preco": "", "duracao": "50"},
            {"nome": "Antigo", "duracao": "30", "ativo": False},
            {"nome": "", "preco": "99", "duracao": "abc"},  # linha vazia (sem nome): ignorada
        ), follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == DADOS + "?msg=servicos_salvos"
    session.expire_all()
    lista = servicos.listar(session, tenant.id, so_ativos=False)
    assert [(s.nome, s.ativo) for s in lista] == [
        ("Limpeza de pele", True), ("Depilação", True), ("Antigo", False)
    ]
    assert lista[0].descricao == "Facial" and lista[1].preco is None
    assert "Serviços salvos." in client_autenticado.get(r.headers["location"]).text


def test_apagar_o_nome_remove_o_servico(client_autenticado, session, tenant):
    servicos.salvar_lista(session, tenant.id, [
        {"nome": "A", "duracao_min": 30}, {"nome": "B", "duracao_min": 30},
    ])
    session.commit()
    r = client_autenticado.post(
        SERVICOS,
        data=_form_servicos({"nome": "", "duracao": "30"}, {"nome": "B", "duracao": "30"}), follow_redirects=False,
    )
    assert r.status_code == 303
    session.expire_all()
    assert [s.nome for s in servicos.listar(session, tenant.id, so_ativos=False)] == ["B"]


def test_servicos_invalido_preserva_o_digitado(client_autenticado, session, tenant):
    servicos.salvar_lista(session, tenant.id, [{"nome": "Existente", "duracao_min": 30}])
    session.commit()
    r = client_autenticado.post(
        SERVICOS,
        data=_form_servicos({"nome": "Novo <i>", "preco": "abc", "duracao": "60", "desc": "d"}),
    )
    assert r.status_code == 422
    assert "Serviço 1: preço inválido (use números, ex.: 120,00)." in r.text
    assert 'value="Novo &lt;i&gt;"' in r.text and 'value="abc"' in r.text
    assert 'value="Existente"' not in r.text  # mostra o que foi digitado, não o salvo
    session.expire_all()
    assert [s.nome for s in servicos.listar(session, tenant.id, so_ativos=False)] == ["Existente"]


def test_servicos_duracao_fora_do_limite(client_autenticado):
    r = client_autenticado.post(SERVICOS, data=_form_servicos({"nome": "A", "duracao": "10"}))
    assert r.status_code == 422 and "entre 15 e 480 minutos" in r.text


def test_servicos_nome_repetido(client_autenticado):
    r = client_autenticado.post(
        SERVICOS,
        data=_form_servicos({"nome": "Peeling", "duracao": "30"},
                            {"nome": "peeling", "duracao": "30"}),
    )
    assert r.status_code == 422 and "já existe outro serviço com esse nome" in r.text


def test_formulario_vazio_apaga_todos_os_servicos(client_autenticado, session, tenant):
    servicos.salvar_lista(session, tenant.id, [{"nome": "A", "duracao_min": 30}])
    session.commit()
    r = client_autenticado.post(SERVICOS, data=_form_servicos({"nome": ""}),
                    follow_redirects=False)
    assert r.status_code == 303
    session.expire_all()
    assert servicos.listar(session, tenant.id, so_ativos=False) == []


def test_erro_em_uma_secao_nao_perde_horario_salvo(client_autenticado, session, tenant):
    gravar(session, tenant.id, abre="08:00", fecha="17:30")
    html = client_autenticado.post(FATOS, data=_form_fatos(site="x")).text
    assert 'value="08:00"' in html and 'value="17:30"' in html


@pytest.mark.parametrize("rota", [FATOS, SERVICOS])
def test_exige_login(client, rota):
    r = client.post(rota, data={}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


@pytest.mark.parametrize("rota,dados", [
    (FATOS, _form_fatos(endereco="Rua Evil")),
    (SERVICOS, _form_servicos({"nome": "Evil", "duracao": "30"})),
])
def test_exige_csrf(client_autenticado, session, tenant, rota, dados):
    r = client_autenticado.post(rota, data=dados, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    session.expire_all()
    assert fatos.obter(session, tenant.id)["endereco"] == "" and servicos.listar(session, tenant.id) == []


def test_msg_arbitraria_nao_vira_html(client_autenticado):
    html = client_autenticado.get(DADOS + "?msg=<script>x</script>").text
    assert "<script>x" not in html


def test_dados_e_aba_valida_mas_rota_post_generica_da_404(client_autenticado):
    assert client_autenticado.post(DADOS, data={}).status_code == 404
    assert client_autenticado.get(DADOS + "/fatos").status_code in (404, 405)


def test_erro_aponta_a_linha_da_tela_mesmo_com_linhas_vazias_antes(client_autenticado):
    r = client_autenticado.post(
        SERVICOS,
        data=_form_servicos({"nome": ""}, {"nome": "", "duracao": "x"},
                            {"nome": "Ruim", "preco": "abc", "duracao": "30"}),
    )
    assert r.status_code == 422 and "Serviço 3: preço inválido" in r.text
