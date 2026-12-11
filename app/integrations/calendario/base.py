from datetime import datetime
from typing import Protocol


class CalendarError(Exception):
    """Falha ao falar com o provedor de agenda (rede, auth, HTTP, formato)."""


class CalendarClient(Protocol):
    nome: str

    def livre(self, inicio: datetime, fim: datetime) -> bool:
        """True se não houver evento ocupando o intervalo [inicio, fim)."""
        ...

    def criar_evento(self, titulo: str, inicio: datetime, fim: datetime, descricao: str) -> str:
        """Cria o evento e devolve o id dele no provedor."""
        ...

    def apagar_evento(self, evento_id: str) -> None:
        """Apaga o evento (usado para desfazer uma reserva que não chegou a ser gravada).
        Evento que já não existe não é erro."""
        ...
