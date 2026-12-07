import json

import pytest

from app.llm import Consumo, FakeLLM, LLMError, RespostaLLM
from app.services import conhecimento, fatos, recuperador, servicos
from app.services.conhecimento import PUBLICADO, RASCUNHO, No
from app.services.recuperador import SaidaInvalida, carregar_base, recuperar
from tests.unit.demo_conhecimento import publicar_demo
from tests.unit.horarios import gravar
from tests.unit.recuperacao import rec


@pytest.fixture()
def base(session, tenant):
    gravar(session, tenant.id, abre="18:00", fecha="21:00")
    servicos.salvar_lista(session, tenant.id, [
        {"nome": "Limpeza de pele", "preco": "120", "duracao_min": "60"},
    ])
    fatos.salvar(
        session, tenant.id,
        {"endereco": "Rua das Acácias, 120, sala 3", "telefone": "(11) 4000-1234"},
    )
    publicar_demo(session, tenant.id)
    return carregar_base(session, tenant.id)


def _resp(texto, consumo=None):
    consumo = consumo or Consumo()
    return RespostaLLM(texto, [], {"role": "assistant", "content": texto}, consumo)


def _recuperar(base, saida, atual="onde fica?", contexto=()):
    llm = FakeLLM([saida])
    return llm, recuperar(llm, base, list(contexto), atual)


def test_base_junta_formulario_servicos_horario_e_so_a_arvore_publicada(session, tenant):
    conhecimento.substituir(session, tenant.id, RASCUNHO, [No("Rascunho", "segredo do rascunho")])
    conhecimento.substituir(session, tenant.id, PUBLICADO, [No("Entrega", "Entregamos em até 5 km.")])
    b = carregar_base(session, tenant.id)
    assert "Dados confirmados do negócio" in b.dados and "Serviços" in b.dados
    assert "Horário de funcionamento" in b.dados
    assert "Entregamos em até 5 km." in b.completo and "Entregamos" not in b.dados
    assert "segredo" not in b.completo
    assert b.completo.startswith(b.dados)


def test_prompt_tem_o_conhecimento_primeiro_e_a_pergunta_por_ultimo(base):
    llm, _ = _recuperar(base, rec("saudacao"), "oi, tudo bem?", [("Cliente", "olá")])
    msgs = llm.chamadas[0]
    assert llm.ferramentas_vistas[0] == [] and llm.so_texto_vistos[0] is True
    assert msgs[0]["role"] == "system"
    assert msgs[0]["content"].startswith("Conhecimento do negócio")
    assert base.completo in msgs[0]["content"]
    assert msgs[0]["content"].index(base.completo) < msgs[0]["content"].index("JSON")
    assert msgs[-1]["role"] == "user"
    assert msgs[-1]["content"].rstrip().endswith("oi, tudo bem?")
    assert "Cliente: olá" in msgs[-1]["content"]
    assert len(msgs) == 2
    # tudo o que varia fica na última mensagem: o bloco de sistema é estável
    llm2, _ = _recuperar(base, rec("saudacao"), "outra pergunta", [])
    assert llm2.chamadas[0][0] == msgs[0]


def test_trecho_literal_e_aceito_pelo_texto_do_conhecimento(base):
    saida = rec("informacao", trechos=["entregamos em ate 5 KM.  taxa de r$ 6,00."])
    _, r = _recuperar(base, saida)
    assert r.trechos == ("Entregamos em até 5 km. Taxa de R$ 6,00.",)  # texto canônico da base
    assert r.intencao == "informacao" and r.suficiente is True


def test_trecho_inventado_ou_curto_e_descartado(base):
    saida = rec("informacao", trechos=["Rua das Flores, 123", "ab", "", "  "], suficiente=True)
    _, r = _recuperar(base, saida)
    assert r.trechos == () and r.transferir is True


def test_trecho_precisa_de_8_caracteres_ou_2_palavras(base):
    _, r = _recuperar(base, rec("informacao", trechos=["Pix", "Entrega", "Pix e", "de um"]))
    assert r.trechos == ()  # curtos demais, de uma palavra ou só palavras vazias
    _, r = _recuperar(base, rec("informacao", trechos=["Taxa de R$ 6,00"]))
    assert r.trechos == ("Taxa de R$ 6,00",)
    _, r = _recuperar(base, rec("informacao", trechos=["Pagamento"]))
    assert r.trechos == ()  # uma palavra só não basta, mesmo com 9 caracteres


def test_trecho_que_e_marcador_de_vazio_e_descartado(base):
    saida = rec("informacao", suficiente=True, trechos=[
        "Ponto de referência: (não cadastrado)", "Serviços: (nenhum cadastrado)",
        "(nenhuma outra informação cadastrada)", "(não cadastrado)",
    ])
    _, r = _recuperar(base, saida)
    assert r.trechos == ()


def test_campos_filtrados_as_chaves_conhecidas(base):
    _, r = _recuperar(base, rec("informacao", campos=["endereco", "Telefone", "senha", 7]))
    assert r.campos == ("endereco", "telefone")
    assert r.transferir is False


def test_campo_vazio_sem_trecho_valido_transfere_em_qualquer_intencao(base):
    for intencao in ("informacao", "saudacao", "agendamento"):
        _, r = _recuperar(base, rec(intencao, campos=["endereco", "site"], suficiente=True))
        assert r.campos == ("endereco",) and r.campos_vazios == ("site",)
        assert r.transferir is True


def test_campo_vazio_com_trecho_valido_da_arvore_nao_transfere(base):
    saida = rec("informacao", campos=["site"], trechos=["Rua das Oliveiras, 123, Centro."])
    _, r = _recuperar(base, saida)
    assert r.campos == () and r.campos_vazios == ("site",)
    assert r.trechos == ("Rua das Oliveiras, 123, Centro.",)
    assert r.transferir is False


def test_campo_vazio_so_aceita_trecho_da_arvore(base):
    # a linha do endereço é do formulário, não da árvore publicada
    saida = rec("informacao", campos=["site"], trechos=["Endereço: Rua das Acácias, 120, sala 3"])
    _, r = _recuperar(base, saida)
    assert r.trechos != () and r.transferir is True
    for linha in ("Ponto de referência: (não cadastrado)", "Ponto de referência",
                  "Limpeza de pele — R$ 120,00 — 60 min", "segunda a sábado, das 18h às 21h"):
        _, r = _recuperar(base, rec("informacao", campos=["site"], trechos=[linha]))
        assert r.transferir is True


def test_titulo_de_secao_da_arvore_nao_vale_pelo_campo_vazio(session, tenant, base):
    conhecimento.substituir(
        session, tenant.id, PUBLICADO, [No("Formas de pagamento", "Pix e cartão aceitos.")]
    )
    b = carregar_base(session, tenant.id)
    _, r = _recuperar(b, rec("informacao", campos=["site"], trechos=["Formas de pagamento"]))
    assert r.trechos != () and r.transferir is True
    _, r = _recuperar(b, rec("informacao", campos=["site"], trechos=["Pix e cartão aceitos."]))
    assert r.transferir is False


def test_intencao_e_campos_aceitam_acento_caixa_e_espaco(base):
    _, r = _recuperar(base, rec(" Informação ", campos=["Endereço", " TELEFONE "]))
    assert r.intencao == "informacao" and r.campos == ("endereco", "telefone")
    _, r = _recuperar(base, rec("Fora do Contexto"))
    assert r.intencao == "fora_do_contexto"
    _, r = _recuperar(base, rec(" Saudacao "))
    assert r.intencao == "saudacao"


def test_campos_trechos_e_suficiente_ausentes_viram_padrao(base):
    _, r = _recuperar(base, '{"intencao": "saudacao"}')
    assert (r.campos, r.trechos, r.suficiente, r.agendamento_tambem) == ((), (), False, False)
    _, r = _recuperar(base, '{"intencao": "informacao", "campos": null, "trechos": "x"}')
    assert r.transferir is True


def test_agendamento_tambem_e_opcional_e_booleano(base):
    _, r = _recuperar(base, rec("informacao", campos=["endereco"], agendamento_tambem=True))
    assert r.agendamento_tambem is True and r.transferir is False
    _, r = _recuperar(base, rec("informacao", campos=["endereco"], agendamento_tambem="sim"))
    assert r.agendamento_tambem is False


def test_decisao_de_transferir_e_do_codigo():
    def r(intencao, suficiente=True, campos=(), trechos=(), vazios=(), arvore=()):
        return recuperador.Recuperacao(
            intencao, tuple(campos), tuple(trechos), suficiente, Consumo(), tuple(vazios),
            False, tuple(arvore),
        )

    assert r("humano").transferir and r("fora_do_contexto").transferir
    assert r("informacao", False, ["endereco"]).transferir
    assert r("informacao", True).transferir  # sem trechos nem campos
    assert not r("informacao", True, ["endereco"]).transferir
    assert not r("informacao", True, trechos=["x"]).transferir
    assert not r("agendamento", False).transferir and not r("saudacao", False).transferir
    assert r("saudacao", vazios=["endereco"]).transferir
    assert r("agendamento", campos=["telefone"], vazios=["endereco"]).transferir
    com_arvore = r("informacao", True, vazios=["endereco"], trechos=["x y"], arvore=["x y"])
    assert not com_arvore.transferir
    assert r("informacao", True, vazios=["endereco"], trechos=["x y"]).transferir


def test_consumo_vem_da_resposta(base):
    llm = FakeLLM([_resp(rec("saudacao"), Consumo(300, 20, 100))])
    assert recuperar(llm, base, [], "oi").consumo == Consumo(300, 20, 100)


def test_json_cercado_por_crases_funciona(base):
    _, r = _recuperar(base, "```json\n" + rec("saudacao") + "\n```")
    assert r.intencao == "saudacao"


@pytest.mark.parametrize("bruto", [
    "isso não é json", "[]", '{"intencao": "xis", "campos": [], "trechos": [], "suficiente": true}',
    '{"campos": [], "trechos": [], "suficiente": true}', '{"intencao": 3}',
])
def test_saida_invalida_levanta_com_o_consumo(base, bruto):
    llm = FakeLLM([_resp(bruto, Consumo(7, 3, 0))])
    with pytest.raises(SaidaInvalida) as e:
        recuperar(llm, base, [], "oi")
    assert e.value.consumo == Consumo(7, 3, 0)
    assert bruto not in str(e.value)  # nada do texto vai em mensagens


def test_erro_do_llm_sobe(base):
    with pytest.raises(LLMError):
        recuperar(FakeLLM([LLMError("timeout")]), base, [], "oi")


def test_recuperador_pede_json_e_tem_limite_proprio_de_tempo(base, monkeypatch):
    from app.core.config import settings

    llm, _ = _recuperar(base, rec("saudacao"))
    assert llm.json_vistos == [True] and llm.limites_vistos == [recuperador.LIMITE_SEG]
    assert recuperador.LIMITE_SEG == 15.0
    monkeypatch.setattr(settings, "llm_timeout", 8.0)
    llm, _ = _recuperar(base, rec("saudacao"))
    assert llm.limites_vistos == [8.0]


def test_json_dump_nao_depende_do_texto_do_modelo():
    assert json.loads(rec("saudacao"))["intencao"] == "saudacao"


def test_ia_nao_configurada_real_levanta_o_erro_certo_e_nao_typeerror(base):
    from app.llm import IaNaoConfigurada, IaNaoConfiguradaError

    with pytest.raises(IaNaoConfiguradaError):
        recuperar(IaNaoConfigurada(), base, [], "oi")
