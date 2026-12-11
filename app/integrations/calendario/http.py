"""Adapters HTTP: Google Calendar API v3 e Microsoft Graph (Outlook / Microsoft 365)."""
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from app.integrations.calendario.base import CalendarError

Token = Callable[[], str]


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("datetime precisa de fuso horário")
    return dt.astimezone(UTC)


def _requisitar(client: httpx.Client, token: Token, provedor: str, metodo: str, url: str, **kw):
    try:
        r = client.request(metodo, url, headers={"Authorization": f"Bearer {token()}"}, **kw)
        r.raise_for_status()
        return r.json()
    except httpx.TimeoutException as e:
        raise CalendarError(f"{provedor}: timeout") from e
    except httpx.HTTPStatusError as e:
        raise CalendarError(f"{provedor}: HTTP {e.response.status_code}") from e
    except (httpx.HTTPError, ValueError) as e:
        raise CalendarError(f"{provedor}: {type(e).__name__}") from e


def _apagar(client: httpx.Client, token: Token, provedor: str, url: str) -> None:
    """DELETE; evento já inexistente (404/410) conta como apagado."""
    try:
        r = client.delete(url, headers={"Authorization": f"Bearer {token()}"})
        if r.status_code in (404, 410):
            return
        r.raise_for_status()
    except httpx.TimeoutException as e:
        raise CalendarError(f"{provedor}: timeout") from e
    except httpx.HTTPStatusError as e:
        raise CalendarError(f"{provedor}: HTTP {e.response.status_code}") from e
    except httpx.HTTPError as e:
        raise CalendarError(f"{provedor}: {type(e).__name__}") from e


class GoogleCalendarClient:
    """Agenda do Google. A conta de serviço precisa ter acesso de edição à agenda."""

    nome = "google"

    def __init__(
        self, calendar_id: str, token: Token, fuso: str = "America/Sao_Paulo",
        client: httpx.Client | None = None,
    ) -> None:
        self.calendar_id = calendar_id
        self.fuso = fuso
        self._token = token
        self._client = client or httpx.Client(
            base_url="https://www.googleapis.com/calendar/v3", timeout=15
        )

    def livre(self, inicio: datetime, fim: datetime) -> bool:
        dados = _requisitar(
            self._client, self._token, self.nome, "POST", "/freeBusy",
            json={
                "timeMin": _utc(inicio).isoformat(),
                "timeMax": _utc(fim).isoformat(),
                "items": [{"id": self.calendar_id}],
            },
        )
        try:
            agenda = dados["calendars"][self.calendar_id]
        except (KeyError, TypeError) as e:
            raise CalendarError("google: formato inesperado no freeBusy") from e
        if agenda.get("errors"):
            raise CalendarError(f"google: {agenda['errors'][0].get('reason', 'erro')}")
        return not agenda.get("busy")

    def criar_evento(self, titulo: str, inicio: datetime, fim: datetime, descricao: str) -> str:
        dados = _requisitar(
            self._client, self._token, self.nome, "POST",
            f"/calendars/{quote(self.calendar_id, safe='')}/events",
            json={
                "summary": titulo,
                "description": descricao,
                "start": {"dateTime": _utc(inicio).isoformat(), "timeZone": self.fuso},
                "end": {"dateTime": _utc(fim).isoformat(), "timeZone": self.fuso},
            },
        )
        if not isinstance(dados, dict) or not dados.get("id"):
            raise CalendarError("google: evento criado sem id")
        return dados["id"]

    def apagar_evento(self, evento_id: str) -> None:
        _apagar(
            self._client, self._token, self.nome,
            f"/calendars/{quote(self.calendar_id, safe='')}/events/{quote(evento_id, safe='')}",
        )


class OutlookCalendarClient:
    """Agenda do Outlook / Microsoft 365 via Microsoft Graph.

    O app no Entra ID precisa da permissão de aplicativo Calendars.ReadWrite.
    """

    nome = "outlook"

    def __init__(
        self, usuario: str, token: Token, fuso: str = "America/Sao_Paulo",
        client: httpx.Client | None = None,
    ) -> None:
        if not usuario:
            raise CalendarError("outlook: OUTLOOK_USUARIO faltando")
        self.usuario = usuario
        self.fuso = fuso
        self._token = token
        self._client = client or httpx.Client(
            base_url="https://graph.microsoft.com/v1.0", timeout=15
        )

    @property
    def _base(self) -> str:
        return f"/users/{quote(self.usuario, safe='@')}"

    @staticmethod
    def _graph_dt(dt: datetime) -> dict[str, str]:
        # Graph quer dateTime sem offset + timeZone separado
        return {"dateTime": _utc(dt).replace(tzinfo=None).isoformat(), "timeZone": "UTC"}

    def livre(self, inicio: datetime, fim: datetime) -> bool:
        dados = _requisitar(
            self._client, self._token, self.nome, "GET", f"{self._base}/calendarView",
            params={
                "startDateTime": _utc(inicio).isoformat(),
                "endDateTime": _utc(fim).isoformat(),
                "$select": "id,showAs,isCancelled",
                "$top": "50",
            },
        )
        try:
            eventos = dados["value"]
        except (KeyError, TypeError) as e:
            raise CalendarError("outlook: formato inesperado no calendarView") from e
        return not any(
            e.get("showAs") != "free" and not e.get("isCancelled") for e in eventos
        )

    def criar_evento(self, titulo: str, inicio: datetime, fim: datetime, descricao: str) -> str:
        dados = _requisitar(
            self._client, self._token, self.nome, "POST", f"{self._base}/events",
            json={
                "subject": titulo,
                "body": {"contentType": "text", "content": descricao},
                "start": self._graph_dt(inicio),
                "end": self._graph_dt(fim),
            },
        )
        if not isinstance(dados, dict) or not dados.get("id"):
            raise CalendarError("outlook: evento criado sem id")
        return dados["id"]

    def apagar_evento(self, evento_id: str) -> None:
        _apagar(
            self._client, self._token, self.nome,
            f"{self._base}/events/{quote(evento_id, safe='')}",
        )
