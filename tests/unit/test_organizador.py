import json

import pytest

from app.llm import FakeLLM
from app.services import configuracao, conhecimento, organizador
from app.services.conhecimento import RASCUNHO, TEXTO_MAX, No
from app.services.organizador import OrganizacaoInvalida

TEXTO = "Corte R$ 120. Atendemos das 9h às 18:30. Telefone 11 99999-0000."


def _json(nos, lacunas=()):
    return json.dumps({"nos": nos, "lacunas": list(lacunas)})


ARVORE = [
    {"titulo": "Preços", "conteudo": "Corte R$ 120", "filhos": []},
    {
        "titulo": "Horário",
        "conteudo": "9h às 18:30",
        "filhos": [{"titulo": "Contato", "conteudo": "11 99999-0000"}],
    },
]


def test_organiza_em_arvore():
    llm = FakeLLM([_json(ARVORE, ["formas de pagamento"])])
    res = organizador.organizar(llm, TEXTO)
    assert [n.titulo for n in res.nos] == ["Preços", "Horário"]
    assert res.nos[1].filhos[0].conteudo == "11 99999-0000"
    assert res.lacunas == ["formas de pagamento"]
    assert res.numeros_ausentes == []
    sistema = llm.chamadas[0][0]["content"]
    assert "horário" in sistema.lower() and "JSON" in sistema
    assert TEXTO in llm.chamadas[0][1]["content"]


def test_aceita_bloco_json():
    llm = FakeLLM([f"Aqui está:\n```json\n{_json(ARVORE)}\n```"])
    assert len(organizador.organizar(llm, TEXTO).nos) == 2


def test_json_invalido_levanta():
    with pytest.raises(OrganizacaoInvalida):
        organizador.organizar(FakeLLM(["isso não é json"]), TEXTO)
    with pytest.raises(OrganizacaoInvalida):
        organizador.organizar(FakeLLM([_json([])]), TEXTO)
    with pytest.raises(OrganizacaoInvalida):
        organizador.organizar(FakeLLM([_json([{"conteudo": "sem título"}])]), TEXTO)


def test_profundidade_maior_que_3_levanta():
    fundo = {"titulo": "A", "conteudo": "", "filhos": [{"titulo": "B", "filhos": [
        {"titulo": "C", "filhos": [{"titulo": "D"}]}]}]}
    with pytest.raises(OrganizacaoInvalida):
        organizador.organizar(FakeLLM([_json([fundo])]), TEXTO)


def test_alerta_numeros_ausentes():
    arvore = [{"titulo": "Horário", "conteudo": "até 18:30", "filhos": []}]
    res = organizador.organizar(FakeLLM([_json(arvore)]), "Corte R$ 120. Fecha às 18:30.")
    assert res.numeros_ausentes == ["120"]


def test_texto_vazio_ou_acima_do_limite_levanta():
    llm = FakeLLM()
    with pytest.raises(OrganizacaoInvalida):
        organizador.organizar(llm, "   ")
    with pytest.raises(OrganizacaoInvalida):
        organizador.organizar(llm, "x" * (TEXTO_MAX + 1))
    assert llm.chamadas == []


def test_organizar_e_gravar_substitui_rascunho_e_zera_editada(session):
    conhecimento.substituir(session, RASCUNHO, [No("Velho")])
    cfg = configuracao.obter(session)
    cfg.informacoes_texto = TEXTO
    cfg.arvore_editada = True
    session.commit()
    res = organizador.organizar_e_gravar(session, FakeLLM([_json(ARVORE)]))
    assert [n.titulo for n in conhecimento.ler(session, RASCUNHO)] == ["Preços", "Horário"]
    assert res.lacunas == []
    assert configuracao.obter(session).arvore_editada is False


def test_organizar_e_gravar_invalido_nao_substitui(session):
    conhecimento.substituir(session, RASCUNHO, [No("Velho")])
    configuracao.obter(session).informacoes_texto = TEXTO
    session.commit()
    with pytest.raises(OrganizacaoInvalida):
        organizador.organizar_e_gravar(session, FakeLLM(["lixo"]))
    assert [n.titulo for n in conhecimento.ler(session, RASCUNHO)] == ["Velho"]


def test_tres_niveis_com_folhas_filhos_vazio_passa():
    arvore = [{"titulo": "A", "conteudo": "", "filhos": [{"titulo": "B", "conteudo": "", "filhos": [
        {"titulo": "C", "conteudo": "x", "filhos": []}]}]}]
    res = organizador.organizar(FakeLLM([_json(arvore)]), "x")
    assert res.nos[0].filhos[0].filhos[0].titulo == "C"


def test_titulo_com_separador_e_substituido():
    r = organizador.organizar(
        FakeLLM([_json([{"titulo": "Pizza > Doce", "conteudo": "R$ 40", "filhos": []}])]),
        "Pizza > Doce R$ 40",
    )
    assert r.nos[0].titulo == "Pizza - Doce"


def test_instrucoes_pedem_duracao_junto_do_servico():
    from app.services.organizador import INSTRUCOES

    assert "duração" in INSTRUCOES and "preço" in INSTRUCOES
    assert "duração de cada serviço" in INSTRUCOES  # também entre as lacunas comuns


def test_instrucoes_pedem_no_proprio_para_endereco_e_contato():
    from app.services.organizador import INSTRUCOES

    assert "endereço" in INSTRUCOES and "Contato" in INSTRUCOES
    assert "literalmente" in INSTRUCOES
    assert "duplicar" in INSTRUCOES  # o trecho pode aparecer nos dois lugares
    assert "faltou: endereço" in INSTRUCOES or "endereço, contato" in INSTRUCOES
