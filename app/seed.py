"""Prepara o banco para uso local: garante a linha de configuração do negócio.

A base de conhecimento é preenchida pelo painel. Idempotente.
Uso: python -m app.seed
"""
from sqlalchemy.orm import Session

from app.services import configuracao


def seed(session: Session) -> None:
    configuracao.obter(session)


if __name__ == "__main__":
    from app.db.session import SessionLocal

    with SessionLocal() as s:
        seed(s)
        print("Configuração pronta.")
