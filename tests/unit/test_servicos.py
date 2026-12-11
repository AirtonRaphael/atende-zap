from decimal import Decimal

import pytest

from app.models import Servico
from app.services import servicos
from app.services.servicos import ServicosInvalidos


def _item(nome, preco="", duracao="60", descricao="", ativo=True):
    return {"nome": nome, "preco": preco, "duracao_min": duracao, "descricao": descricao,
            "ativo": ativo}


def _salvar(session, tenant_id, *itens):
    servicos.salvar_lista(session, tenant_id, list(itens))


def test_salvar_e_listar_na_ordem(session, tenant):
    _salvar(
        session, tenant.id, _item("Limpeza de pele", "120", "60"),
        _item("Depilação completa", "", "50", "Corpo todo"),
    )
    lista = servicos.listar(session, tenant.id)
    assert [s.nome for s in lista] == ["Limpeza de pele", "Depilação completa"]
    assert lista[0].preco == Decimal("120.00") and lista[1].preco is None
    assert lista[1].duracao_min == 50 and lista[1].descricao == "Corpo todo"
    assert [s.ordem for s in lista] == [0, 1]


def test_salvar_substitui_a_lista(session, tenant):
    _salvar(session, tenant.id, _item("A"), _item("B"))
    _salvar(session, tenant.id, _item("C"))
    assert [s.nome for s in servicos.listar(session, tenant.id, so_ativos=False)] == ["C"]


def test_inativos_so_com_flag(session, tenant):
    _salvar(session, tenant.id, _item("A"), _item("B", ativo=False))
    assert [s.nome for s in servicos.listar(session, tenant.id)] == ["A"]
    assert [s.nome for s in servicos.listar(session, tenant.id, so_ativos=False)] == ["A", "B"]


@pytest.mark.parametrize(
    "texto,esperado",
    [("120", "120.00"), ("120,5", "120.50"), ("R$ 1.200,50", "1200.50"), ("0", "0.00"),
     ("99.90", "99.90"), ("1.200", "1200.00"), ("12.345,60", "12345.60"), (" 80 ", "80.00")],
)
def test_preco_aceita_formatos_brasileiros(session, tenant, texto, esperado):
    _salvar(session, tenant.id, _item("A", texto))
    assert servicos.listar(session, tenant.id)[0].preco == Decimal(esperado)


@pytest.mark.parametrize(
    "ruim,msg",
    [
        (_item("", "10"), "Serviço 1: informe o nome."),
        (_item("A", "abc"), "Serviço 1: preço inválido (use números, ex.: 120,00)."),
        (_item("A", "-5"), "Serviço 1: preço inválido (use números, ex.: 120,00)."),
        (_item("A", "10", "14"), "Serviço 1: a duração deve ficar entre 15 e 480 minutos."),
        (_item("A", "10", "481"), "Serviço 1: a duração deve ficar entre 15 e 480 minutos."),
        (_item("A", "10", ""), "Serviço 1: a duração deve ficar entre 15 e 480 minutos."),
        (_item("A", "10", "x"), "Serviço 1: a duração deve ficar entre 15 e 480 minutos."),
        (_item("N" * 121), "Serviço 1: o nome passa de 120 caracteres."),
        (_item("A", descricao="d" * 301), "Serviço 1: a descrição passa de 300 caracteres."),
    ],
)
def test_validacoes_nao_gravam_nada(session, tenant, ruim, msg):
    _salvar(session, tenant.id, _item("Existente"))
    with pytest.raises(ServicosInvalidos) as e:
        _salvar(session, tenant.id, ruim)
    assert str(e.value) == msg
    assert [s.nome for s in servicos.listar(session, tenant.id, so_ativos=False)] == ["Existente"]


def test_mensagem_aponta_a_linha(session, tenant):
    with pytest.raises(ServicosInvalidos) as e:
        _salvar(session, tenant.id, _item("Bom"), _item("Ruim", "x"))
    assert str(e.value).startswith("Serviço 2:")


def test_nome_repetido_sem_acento_e_caixa(session, tenant):
    with pytest.raises(ServicosInvalidos) as e:
        _salvar(session, tenant.id, _item("Depilação"), _item(" DEPILACAO "))
    assert str(e.value) == "Serviço 2: já existe outro serviço com esse nome."


def test_limite_de_servicos(session, tenant):
    with pytest.raises(ServicosInvalidos) as e:
        servicos.salvar_lista(session, tenant.id, [_item(f"S{i}") for i in range(servicos.MAXIMO + 1)])
    assert str(e.value) == f"Cadastre até {servicos.MAXIMO} serviços."


def test_lista_vazia_apaga_tudo(session, tenant):
    _salvar(session, tenant.id, _item("A"))
    servicos.salvar_lista(session, tenant.id, [])
    assert servicos.listar(session, tenant.id, so_ativos=False) == []


def test_descrever(session, tenant):
    _salvar(
        session, tenant.id, _item("Limpeza de pele", "120", "60"), _item("Depilação completa", "", "50"),
        _item("Peeling", "1200,5", "30"),
    )
    assert servicos.descrever(servicos.listar(session, tenant.id)) == (
        "Serviços (nome — preço — duração):\n"
        "- Limpeza de pele — R$ 120,00 — 60 min\n"
        "- Depilação completa — sob consulta — 50 min\n"
        "- Peeling — R$ 1.200,50 — 30 min"
    )


def test_descrever_vazio():
    assert servicos.descrever([]) == "Serviços: (nenhum cadastrado)"


def test_descrever_uma_linha_por_servico(session, tenant):
    _salvar(session, tenant.id, _item("A\nB", "10", "30"))
    assert "\n" not in servicos.descrever(servicos.listar(session, tenant.id)).split("\n", 1)[1]


def test_buscar_igualdade_sem_acento_e_caixa(session, tenant):
    _salvar(session, tenant.id, _item("Depilação completa"), _item("Limpeza de pele"))
    assert servicos.buscar(session, tenant.id, "depilacao COMPLETA").nome == "Depilação completa"
    assert servicos.buscar(session, tenant.id, "  Limpeza de pele ").nome == "Limpeza de pele"


def test_buscar_palavra_inteira_do_nome_unica(session, tenant):
    _salvar(session, tenant.id, _item("Depilação completa"), _item("Limpeza de pele"))
    assert servicos.buscar(session, tenant.id, "limpeza").nome == "Limpeza de pele"
    assert servicos.buscar(session, tenant.id, "pele").nome == "Limpeza de pele"
    assert servicos.buscar(session, tenant.id, "depilacao").nome == "Depilação completa"


def test_buscar_contencao_nos_dois_sentidos_quando_unica(session, tenant):
    _salvar(session, tenant.id, _item("Depilação completa", "", "50"))
    assert servicos.buscar(session, tenant.id, "depilação").nome == "Depilação completa"
    _salvar(session, tenant.id, _item("Depilação", "", "30"))
    assert servicos.buscar(session, tenant.id, "depilação completa").nome == "Depilação"


def test_buscar_contencao_ambigua_devolve_none(session, tenant):
    _salvar(session, tenant.id, _item("Depilação axila"), _item("Depilação perna"))
    assert servicos.buscar(session, tenant.id, "depilação") is None
    assert servicos.buscar(session, tenant.id, "depilação axila").nome == "Depilação axila"  # exato


def test_buscar_pedido_composto_casa_o_unico_nome_contido(session, tenant):
    # comportamento escolhido: "corte e barba" contém a palavra do único serviço "Corte";
    # aceito porque a ferramenta ecoa o nome resolvido e o bot confirma com o cliente
    _salvar(session, tenant.id, _item("Corte", "40", "30"), _item("Unha", "30", "30"))
    assert servicos.buscar(session, tenant.id, "corte e barba").nome == "Corte"
    assert servicos.buscar(session, tenant.id, "unhas em gel") is None  # "unhas" não é a palavra "unha"
    assert servicos.buscar(session, tenant.id, "Limpeza de pele facial") is None


def test_nome_ecoado_difere_do_pedido(session, tenant):
    _salvar(session, tenant.id, _item("Corte", "40", "30"))
    achado = servicos.buscar(session, tenant.id, "corte e barba")
    assert achado.nome != "corte e barba"  # o bot vê a diferença no campo `servico`


def test_buscar_pedaco_de_palavra_nao_vale(session, tenant):
    _salvar(session, tenant.id, _item("Limpeza de pele"))
    assert servicos.buscar(session, tenant.id, "lim") is None
    assert servicos.buscar(session, tenant.id, "pel") is None


def test_buscar_aproximado(session, tenant):
    _salvar(session, tenant.id, _item("Depilação completa"), _item("Limpeza de pele"))
    assert servicos.buscar(session, tenant.id, "depilaçao complet").nome == "Depilação completa"
    assert servicos.buscar(session, tenant.id, "limpesa de pele").nome == "Limpeza de pele"


def test_buscar_ambiguo_ou_inexistente(session, tenant):
    _salvar(session, tenant.id, _item("Massagem relaxante"), _item("Massagem modeladora"))
    assert servicos.buscar(session, tenant.id, "massagem") is None
    assert servicos.buscar(session, tenant.id, "Manicure") is None
    assert servicos.buscar(session, tenant.id, "") is None
    assert servicos.buscar(session, tenant.id, "  ") is None


def test_buscar_ignora_inativos(session, tenant):
    _salvar(session, tenant.id, _item("Antigo", ativo=False))
    assert servicos.buscar(session, tenant.id, "Antigo") is None


def test_sugestoes_inclui_o_nome_contido_no_pedido(session, tenant):
    _salvar(session, tenant.id, _item("Depilação"), _item("Corte"))
    assert servicos.sugestoes(session, tenant.id, "Depilação completa")[:1] == ["Depilação"]
    assert servicos.buscar(session, tenant.id, "Depilação completa").nome == "Depilação"


def test_preco_decimal_estranho_vira_erro_de_validacao(session, tenant):
    for estranho in (Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity")):
        with pytest.raises(ServicosInvalidos, match="preço inválido"):
            _salvar(session, tenant.id, _item("A", estranho))


def test_sugestoes(session, tenant):
    _salvar(
        session, tenant.id, _item("Massagem relaxante"), _item("Massagem modeladora"), _item("Manicure"),
        _item("Limpeza de pele"),
    )
    s = servicos.sugestoes(session, tenant.id, "massagem")
    assert set(s) >= {"Massagem relaxante", "Massagem modeladora"}
    assert "Limpeza de pele" not in s and len(s) <= 5
    assert servicos.sugestoes(session, tenant.id, "xyzxyz") == []


def test_modelo_registrado(session, tenant):
    session.add(Servico(tenant_id=tenant.id, nome="A", duracao_min=30))
    session.commit()
    s = servicos.listar(session, tenant.id)[0]
    assert s.ativo is True and s.preco is None and s.descricao == "" and s.ordem == 0


def test_catalogo_e_isolado_por_tenant(session, tenant):
    from app.models.tenant import Tenant

    outro = Tenant(slug="outro-servicos", nome="Outro negócio")
    session.add(outro)
    session.commit()
    _salvar(session, tenant.id, _item("Corte"))
    _salvar(session, outro.id, _item("Manicure"))
    assert [s.nome for s in servicos.listar(session, tenant.id)] == ["Corte"]
    assert [s.nome for s in servicos.listar(session, outro.id)] == ["Manicure"]
