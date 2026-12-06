import pytest

from app.models import Faq
from app.seed import FAQ_DEMO, seed_faq
from app.services.faq import (
    FAQ_MAX_CARACTERES,
    buscar,
    formatar_todos,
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


def test_formatar_todos_lista_faq_ativo(session):
    session.add_all([
        Faq(pergunta="Abre domingo?", resposta="Sim.", palavras_chave="domingo"),
        Faq(pergunta="Tem wifi?", resposta="Não.", palavras_chave="wifi", ativo=False),
    ])
    session.flush()
    assert formatar_todos(session) == "P: Abre domingo?\nR: Sim."


def test_formatar_todos_vazio(session):
    assert formatar_todos(session) == ""


def test_formatar_todos_acima_do_limite_usa_os_10_mais_relevantes(session):
    for i in range(40):
        session.add(Faq(pergunta=f"Pergunta {i}?", resposta="x" * 500, palavras_chave=f"k{i}"))
    session.add(Faq(pergunta="Aceita pix?", resposta="Sim.", palavras_chave="pix"))
    session.flush()
    texto = formatar_todos(session, "aceita pix?")
    assert texto.startswith("P: Aceita pix?\nR: Sim.")  # o mais relevante primeiro
    assert texto.count("P: ") == 10
    assert len(texto) <= FAQ_MAX_CARACTERES == 12000


def test_formatar_todos_corta_no_limite(session):
    for i in range(12):
        session.add(Faq(pergunta=f"P{i}?", resposta="y" * 3000, palavras_chave=f"k{i}"))
    session.flush()
    assert len(formatar_todos(session, "oi")) <= FAQ_MAX_CARACTERES
