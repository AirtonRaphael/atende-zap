from app.core.config import Settings, settings
from app.integrations.calendario.base import CalendarClient, CalendarError
from app.integrations.calendario.fake import FakeCalendar
from app.integrations.calendario.http import GoogleCalendarClient, OutlookCalendarClient
from app.integrations.calendario.token import (
    google_de_arquivo,
    microsoft_client_credentials,
)


def criar_calendario(cfg: Settings = settings) -> CalendarClient:
    """CALENDAR_PROVIDER: google | outlook | fake."""
    match cfg.calendar_provider:
        case "fake":
            return FakeCalendar()
        case "google":
            if not cfg.google_service_account_file:
                raise CalendarError("google: GOOGLE_SERVICE_ACCOUNT_FILE faltando")
            return GoogleCalendarClient(
                cfg.google_calendar_id,
                google_de_arquivo(cfg.google_service_account_file),
                cfg.agenda_fuso,
            )
        case "outlook":
            return OutlookCalendarClient(
                cfg.outlook_usuario,
                microsoft_client_credentials(
                    cfg.outlook_tenant_id, cfg.outlook_client_id, cfg.outlook_client_secret
                ),
                cfg.agenda_fuso,
            )
    raise ValueError(f"CALENDAR_PROVIDER inválido: {cfg.calendar_provider!r}")


__all__ = [
    "CalendarClient", "CalendarError", "FakeCalendar", "GoogleCalendarClient",
    "OutlookCalendarClient", "criar_calendario",
]
