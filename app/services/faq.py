"""FAQ como conhecimento do agente: texto para o prompt e busca por palavra-chave.

O FAQ costuma ser pequeno e vai inteiro no prompt (sem RAG). Acima de
`FAQ_MAX_CARACTERES`, a busca escolhe só os itens mais relevantes para a mensagem.
"""
import re
import unicodedata
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Faq

# Limite da plataforma (economia): acima disso, só os itens mais relevantes vão ao prompt.
FAQ_MAX_CARACTERES = 12000
FAQ_ITENS_RELEVANTES = 10

PESO_PALAVRA_CHAVE = 3
PESO_PALAVRA_PERGUNTA = 1

STOPWORDS = frozenset(
    "a o as os um uma de da do das dos e em no na nos nas por para com sem que "
    "qual quais quando onde como se eu voce voces vcs me te tem ter ser sao "
    "e ou ao aos pra pro oi ola bom boa dia tarde noite obrigado obrigada".split()
)


@dataclass(frozen=True)
class Resultado:
    faq: Faq
    score: int


def normalizar(texto: str) -> str:
    """Minúsculas e sem acento: 'Horário' -> 'horario'."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return sem_acento.lower()


def tokens(texto: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", normalizar(texto)) if t not in STOPWORDS}


def palavras_chave(faq: Faq) -> set[str]:
    return {normalizar(p).strip() for p in faq.palavras_chave.split(",") if p.strip()}


PREFIXO_MINIMO = 4


def casa_token(chave: str, msg_tokens: set[str]) -> bool:
    """Igualdade, ou prefixo para cobrir flexões simples: 'abre' casa com 'abrem'."""
    if chave in msg_tokens:
        return True
    return len(chave) >= PREFIXO_MINIMO and any(t.startswith(chave) for t in msg_tokens)


def pontuar(mensagem: str, faq: Faq) -> int:
    msg_tokens = tokens(mensagem)
    if not msg_tokens:
        return 0
    msg_norm = normalizar(mensagem)
    chaves = palavras_chave(faq)
    # chave de várias palavras ("sem gluten") casa por substring; chave simples, por token
    acertos_chave = sum(
        1 for c in chaves if (c in msg_norm if " " in c else casa_token(c, msg_tokens))
    )
    acertos_pergunta = len(msg_tokens & tokens(faq.pergunta))
    return acertos_chave * PESO_PALAVRA_CHAVE + acertos_pergunta * PESO_PALAVRA_PERGUNTA


def ranquear(mensagem: str, faqs: list[Faq], limite: int = 3, minimo: int = 1) -> list[Resultado]:
    resultados = [Resultado(f, pontuar(mensagem, f)) for f in faqs if f.ativo]
    resultados = [r for r in resultados if r.score >= minimo]
    resultados.sort(key=lambda r: (-r.score, r.faq.id))
    return resultados[:limite]


def buscar(session: Session, mensagem: str, limite: int = 3, minimo: int = 1) -> list[Resultado]:
    faqs = list(session.scalars(select(Faq).where(Faq.ativo.is_(True))))
    return ranquear(mensagem, faqs, limite, minimo)


def _formatar(faqs: list[Faq]) -> str:
    return "\n\n".join(f"P: {f.pergunta}\nR: {f.resposta}" for f in faqs)


def formatar_todos(session: Session, mensagem: str = "") -> str:
    """FAQ ativo inteiro como texto do prompt ("" se vazio).

    Acima de `FAQ_MAX_CARACTERES`, só os 10 itens mais relevantes para `mensagem`
    (completando com os primeiros cadastrados) e, por garantia, cortado no limite.
    """
    faqs = list(session.scalars(select(Faq).where(Faq.ativo.is_(True)).order_by(Faq.id)))
    texto = _formatar(faqs)
    if len(texto) <= FAQ_MAX_CARACTERES:
        return texto
    escolhidos = [r.faq for r in ranquear(mensagem, faqs, limite=FAQ_ITENS_RELEVANTES)]
    escolhidos += [f for f in faqs if f not in escolhidos][
        : FAQ_ITENS_RELEVANTES - len(escolhidos)
    ]
    return _formatar(escolhidos)[:FAQ_MAX_CARACTERES]
