"""Consumo de tokens das respostas do bot, para a aba IA do painel."""
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Mensagem


def _milhar(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def do_mes(session: Session) -> dict[str, str]:
    """Tokens das respostas do bot no mês corrente (UTC), já formatados."""
    inicio = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    entrada, saida, cache = session.execute(
        select(
            func.coalesce(func.sum(Mensagem.tokens_entrada), 0),
            func.coalesce(func.sum(Mensagem.tokens_saida), 0),
            func.coalesce(func.sum(Mensagem.tokens_cache), 0),
        ).where(Mensagem.criado_em >= inicio)
    ).one()
    return {"entrada": _milhar(entrada), "saida": _milhar(saida), "cache": _milhar(cache)}
