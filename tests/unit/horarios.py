"""Ajuda dos testes: grava o horário de funcionamento no banco (fonte única)."""
from sqlalchemy.orm import Session

from app.services import horario

SEG_A_SAB = (0, 1, 2, 3, 4, 5)


def gravar(
    session: Session,
    abre: str = "09:00",
    fecha: str = "18:00",
    dias: tuple[int, ...] = SEG_A_SAB,
    duracao: int = 60,
) -> None:
    horario.salvar(session, {d: ((abre, fecha) if d in dias else None) for d in range(7)}, duracao)
