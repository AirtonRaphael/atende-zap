import pytest

from app.models import Faq
from app.seed import FAQ_DEMO, seed_faq
from app.services.faq import (
    SEM_RESPOSTA,
    buscar,
    e_sem_resposta,
    montar_prompt,
    normalizar,
    pontuar,
    ranquear,
    tokens,
)


def _faq(id_: int, pergunta: str, chaves: str, ativo: bool = True) -> Faq:
    return Faq(
        id=id_, pergunta=pergunta, resposta=f"resp {id_}", palavras_chave=chaves, ativo=ativo
    )


HORARIO = _faq(1, "Qual o horário de funcionamento?", "horário,abre,fecha")
ENTREGA = _faq(2, "Vocês fazem entrega?", "entrega,delivery,taxa")
GLUTEN = _faq(3, "Tem opção sem glúten?", "sem glúten,vegana")


def test_normalizar_remove_acento_e_caixa():
    assert normalizar("HORÁRIO Ção") == "horario cao"


def test_tokens_ignora_stopwords():
    assert tokens("Oi, qual o horário de vocês?") == {"horario"}


def test_pontuar_palavra_chave_pesa_mais_que_pergunta():
    assert pontuar("que horas abre?", HORARIO) == 3  # chave "abre"
    assert pontuar("funcionamento", HORARIO) == 1  # só palavra da pergunta
    assert pontuar("horario", HORARIO) == 4  # chave + pergunta


def test_pontuar_chave_composta_por_substring():
    assert pontuar("vocês têm pizza SEM GLUTEN?", GLUTEN) >= 3


def test_pontuar_prefixo_cobre_flexao():
    assert pontuar("vcs abrem hoje?", HORARIO) == 3
    assert pontuar("ab", _faq(5, "x", "ab")) == 3  # chave curta: só igualdade
    assert pontuar("abacaxi", _faq(5, "x", "ab")) == 0


def test_pontuar_mensagem_vazia_ou_so_stopwords():
    assert pontuar("", HORARIO) == 0
    assert pontuar("oi bom dia", HORARIO) == 0


def test_ranquear_ordena_filtra_e_limita():
    faqs = [HORARIO, ENTREGA, GLUTEN]
    res = ranquear("qual a taxa de entrega e que horas abre?", faqs, limite=2)
    assert [r.faq.id for r in res] == [2, 1]
    assert ranquear("quero falar de futebol", faqs) == []


def test_ranquear_ignora_inativo():
    inativo = _faq(9, "Abre feriado?", "feriado", ativo=False)
    assert ranquear("abre no feriado?", [inativo]) == []


@pytest.mark.parametrize(
    ("mensagem", "pergunta_esperada"),
    [
        ("que horas vcs abrem hoje?", "Qual o horário de funcionamento?"),
        ("faz delivery? qual a taxa?", "Vocês fazem entrega?"),
        ("aceita pix?", "Quais as formas de pagamento?"),
        ("tem pizza vegana?", "Tem opção sem glúten ou vegana?"),
        ("qual o endereço?", "Onde fica a pizzaria?"),
    ],
)
def test_buscar_no_seed(session, mensagem, pergunta_esperada):
    seed_faq(session)
    res = buscar(session, mensagem)
    assert res and res[0].faq.pergunta == pergunta_esperada


def test_buscar_sem_match_retorna_vazio(session):
    seed_faq(session)
    assert buscar(session, "qual a capital da França?") == []
    assert len(FAQ_DEMO) == 7


def test_montar_prompt_restringe_ao_faq():
    res = ranquear("horario", [HORARIO])
    msgs = montar_prompt("  Que horas abre?  ", res, negocio="Loja X")
    assert [m["role"] for m in msgs] == ["system", "user"]
    sistema = msgs[0]["content"]
    assert "Loja X" in sistema
    assert SEM_RESPOSTA in sistema
    assert "P: Qual o horário de funcionamento?\nR: resp 1" in sistema
    assert msgs[1]["content"] == "Que horas abre?"


def test_montar_prompt_sem_resultados():
    assert "(vazio)" in montar_prompt("oi", [])[0]["content"]


def test_e_sem_resposta():
    assert e_sem_resposta(" nao_sei ")
    assert e_sem_resposta("NAO_SEI.")
    assert not e_sem_resposta("Abrimos às 18h.")
