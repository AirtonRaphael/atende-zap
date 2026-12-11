from dataclasses import dataclass
from datetime import datetime

from app.integrations.calendario.base import CalendarError


@dataclass
class EventoFake:
    id: str
    titulo: str
    inicio: datetime
    fim: datetime
    descricao: str


class FakeCalendar:
    """Agenda em memória para testes e demo sem credenciais."""

    nome = "fake"

    def __init__(self, falhar: bool = False) -> None:
        self.eventos: list[EventoFake] = []
        self.falhar = falhar

    def _checar(self) -> None:
        if self.falhar:
            raise CalendarError("fake: indisponível")

    def livre(self, inicio: datetime, fim: datetime) -> bool:
        self._checar()
        return not any(e.inicio < fim and e.fim > inicio for e in self.eventos)

    def criar_evento(self, titulo: str, inicio: datetime, fim: datetime, descricao: str) -> str:
        self._checar()
        evento = EventoFake(f"fake-{len(self.eventos) + 1}", titulo, inicio, fim, descricao)
        self.eventos.append(evento)
        return evento.id

    def apagar_evento(self, evento_id: str) -> None:
        self._checar()
        self.eventos = [e for e in self.eventos if e.id != evento_id]
