import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import Settings
from app.integrations.calendario import (
    CalendarError,
    FakeCalendar,
    GoogleCalendarClient,
    OutlookCalendarClient,
    criar_calendario,
)
from app.integrations.calendario.token import (
    GOOGLE_ESCOPO,
    TokenCache,
    google_conta_servico,
    google_de_arquivo,
    microsoft_client_credentials,
)

BRT = timezone(timedelta(hours=-3))
INICIO = datetime(2026, 12, 10, 19, 0, tzinfo=BRT)  # 22:00 UTC
FIM = INICIO + timedelta(hours=1)


def _client(handler, base="http://api") -> httpx.Client:
    return httpx.Client(base_url=base, transport=httpx.MockTransport(handler))


def _token() -> str:
    return "tok"


# Fake
def test_fake_conflito_e_criacao():
    cal = FakeCalendar()
    assert cal.livre(INICIO, FIM)
    assert cal.criar_evento("t", INICIO, FIM, "d") == "fake-1"
    assert not cal.livre(INICIO + timedelta(minutes=30), FIM + timedelta(minutes=30))
    assert cal.livre(FIM, FIM + timedelta(hours=1))  # encostado não conflita


def test_fake_apagar_evento():
    cal = FakeCalendar()
    evento = cal.criar_evento("t", INICIO, FIM, "d")
    cal.apagar_evento(evento)
    assert cal.eventos == [] and cal.livre(INICIO, FIM)
    cal.apagar_evento("inexistente")  # idempotente


def test_google_apagar_evento():
    vistos = {}

    def handler(req):
        vistos["metodo"], vistos["path"] = req.method, req.url.raw_path.decode()
        return httpx.Response(204)

    cal = GoogleCalendarClient("a@b", _token, client=_client(handler))
    cal.apagar_evento("evt/1")
    assert vistos == {"metodo": "DELETE", "path": "/calendars/a%40b/events/evt%2F1"}
    cal = GoogleCalendarClient("a", _token, client=_client(lambda r: httpx.Response(410)))
    cal.apagar_evento("x")  # já apagado: sem erro
    cal = GoogleCalendarClient("a", _token, client=_client(lambda r: httpx.Response(403)))
    with pytest.raises(CalendarError, match="HTTP 403"):
        cal.apagar_evento("x")


def test_outlook_apagar_evento():
    vistos = {}

    def handler(req):
        vistos["metodo"], vistos["path"] = req.method, req.url.path
        return httpx.Response(204)

    cal = OutlookCalendarClient("u@x", _token, client=_client(handler))
    cal.apagar_evento("AAMk")
    assert vistos == {"metodo": "DELETE", "path": "/users/u@x/events/AAMk"}
    cal = OutlookCalendarClient("u@x", _token, client=_client(lambda r: httpx.Response(404)))
    cal.apagar_evento("x")
    cal = OutlookCalendarClient("u@x", _token, client=_client(lambda r: httpx.Response(500)))
    with pytest.raises(CalendarError, match="HTTP 500"):
        cal.apagar_evento("x")


def test_fake_falhando():
    with pytest.raises(CalendarError):
        FakeCalendar(falhar=True).livre(INICIO, FIM)


# Google
def test_google_freebusy_livre_e_ocupado():
    vistos = []

    def handler(req):
        vistos.append((req.url.path, json.loads(req.content), req.headers["authorization"]))
        busy = [] if len(vistos) == 1 else [{"start": "x", "end": "y"}]
        return httpx.Response(200, json={"calendars": {"agenda@x": {"busy": busy}}})

    cal = GoogleCalendarClient("agenda@x", _token, client=_client(handler))
    assert cal.livre(INICIO, FIM) is True
    assert cal.livre(INICIO, FIM) is False
    path, corpo, auth = vistos[0]
    assert path == "/freeBusy"
    assert auth == "Bearer tok"
    assert corpo["timeMin"] == "2026-12-10T22:00:00+00:00"
    assert corpo["items"] == [{"id": "agenda@x"}]


def test_google_freebusy_erro_da_agenda():
    resp = {"calendars": {"a": {"errors": [{"reason": "notFound"}]}}}
    cal = GoogleCalendarClient(
        "a", _token, client=_client(lambda r: httpx.Response(200, json=resp))
    )
    with pytest.raises(CalendarError, match="notFound"):
        cal.livre(INICIO, FIM)


def test_google_criar_evento():
    vistos = {}

    def handler(req):
        vistos["path"] = req.url.raw_path.decode()
        vistos["corpo"] = json.loads(req.content)
        return httpx.Response(200, json={"id": "evt123"})

    cal = GoogleCalendarClient("loja@grupo.calendar", _token, client=_client(handler))
    assert cal.criar_evento("Reserva", INICIO, FIM, "desc") == "evt123"
    assert vistos["path"] == "/calendars/loja%40grupo.calendar/events"
    assert vistos["corpo"]["start"] == {
        "dateTime": "2026-12-10T22:00:00+00:00", "timeZone": "America/Sao_Paulo",
    }
    assert vistos["corpo"]["summary"] == "Reserva"


@pytest.mark.parametrize(
    ("resposta", "trecho"),
    [
        (httpx.Response(403, json={}), "HTTP 403"),
        (httpx.Response(200, json={}), "sem id"),
        (httpx.Response(200, content=b"x"), "JSONDecodeError"),
    ],
)
def test_google_erros(resposta, trecho):
    cal = GoogleCalendarClient("a", _token, client=_client(lambda r: resposta))
    with pytest.raises(CalendarError, match=trecho):
        cal.criar_evento("t", INICIO, FIM, "d")


def test_google_formato_inesperado_e_timeout():
    cal = GoogleCalendarClient("a", _token, client=_client(lambda r: httpx.Response(200, json={})))
    with pytest.raises(CalendarError, match="formato"):
        cal.livre(INICIO, FIM)

    def lento(req):
        raise httpx.ReadTimeout("x", request=req)

    with pytest.raises(CalendarError, match="timeout"):
        GoogleCalendarClient("a", _token, client=_client(lento)).livre(INICIO, FIM)


def test_datetime_sem_fuso_rejeitado():
    cal = GoogleCalendarClient("a", _token, client=_client(lambda r: httpx.Response(200)))
    with pytest.raises(ValueError, match="fuso"):
        cal.livre(datetime(2026, 12, 10, 19), FIM)


# Outlook
def test_outlook_calendarview():
    vistos = {}
    eventos = [{"id": "1", "showAs": "free"}, {"id": "2", "showAs": "busy", "isCancelled": True}]

    def handler(req):
        vistos["path"] = req.url.path
        vistos["params"] = dict(req.url.params)
        return httpx.Response(200, json={"value": eventos})

    cal = OutlookCalendarClient("agenda@loja.com", _token, client=_client(handler))
    assert cal.livre(INICIO, FIM) is True  # livre e cancelado não bloqueiam
    assert vistos["path"] == "/users/agenda@loja.com/calendarView"
    assert vistos["params"]["startDateTime"] == "2026-12-10T22:00:00+00:00"

    eventos.append({"id": "3", "showAs": "tentative"})
    assert cal.livre(INICIO, FIM) is False


def test_outlook_criar_evento():
    vistos = {}

    def handler(req):
        vistos["metodo"], vistos["path"] = req.method, req.url.path
        vistos["corpo"] = json.loads(req.content)
        return httpx.Response(201, json={"id": "AAMk"})

    cal = OutlookCalendarClient("agenda@loja.com", _token, client=_client(handler))
    assert cal.criar_evento("Reserva", INICIO, FIM, "desc") == "AAMk"
    assert (vistos["metodo"], vistos["path"]) == ("POST", "/users/agenda@loja.com/events")
    assert vistos["corpo"]["start"] == {"dateTime": "2026-12-10T22:00:00", "timeZone": "UTC"}
    assert vistos["corpo"]["body"] == {"contentType": "text", "content": "desc"}


def test_outlook_erros():
    with pytest.raises(CalendarError, match="OUTLOOK_USUARIO"):
        OutlookCalendarClient("", _token)
    cal = OutlookCalendarClient(
        "u@x", _token, client=_client(lambda r: httpx.Response(200, json={}))
    )
    with pytest.raises(CalendarError, match="formato"):
        cal.livre(INICIO, FIM)
    with pytest.raises(CalendarError, match="sem id"):
        cal.criar_evento("t", INICIO, FIM, "d")
    cal = OutlookCalendarClient("u@x", _token, client=_client(lambda r: httpx.Response(401)))
    with pytest.raises(CalendarError, match="HTTP 401"):
        cal.livre(INICIO, FIM)


# Tokens
class Relogio:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def test_token_cache_reusa_e_renova_perto_de_expirar():
    relogio, chamadas = Relogio(), []

    def buscar():
        chamadas.append(1)
        return f"t{len(chamadas)}", 3600

    cache = TokenCache(buscar, relogio)
    assert cache() == "t1"
    relogio.t += 3000
    assert cache() == "t1"
    relogio.t += 560  # faltam 40s: renova
    assert cache() == "t2"


@pytest.fixture(scope="module")
def chave_rsa():
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = k.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return pem, k.public_key()


def test_google_conta_servico_assina_jwt(chave_rsa):
    pem, publica = chave_rsa
    vistos = {}

    def handler(req):
        vistos.update({k: v[0] for k, v in parse_qs(req.content.decode()).items()})
        return httpx.Response(200, json={"access_token": "ya29", "expires_in": 3599})

    info = {"client_email": "bot@proj.iam.gserviceaccount.com", "private_key": pem,
            "token_uri": "http://auth/token"}
    token = google_conta_servico(info, client=_client(handler, "http://auth"))
    assert token() == "ya29"
    assert vistos["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
    claims = jwt.decode(vistos["assertion"], publica, algorithms=["RS256"],
                        audience="http://auth/token")
    assert claims["iss"] == "bot@proj.iam.gserviceaccount.com"
    assert claims["scope"] == GOOGLE_ESCOPO


def test_google_conta_servico_erros(tmp_path):
    with pytest.raises(CalendarError, match="incompleto"):
        google_conta_servico({"client_email": "x"})
    with pytest.raises(CalendarError, match="não li"):
        google_de_arquivo(str(tmp_path / "nao-existe.json"))


def test_microsoft_client_credentials():
    vistos = {}

    def handler(req):
        vistos["path"] = req.url.path
        vistos.update({k: v[0] for k, v in parse_qs(req.content.decode()).items()})
        return httpx.Response(200, json={"access_token": "eyJ", "expires_in": 3599})

    token = microsoft_client_credentials(
        "tenant1", "cli", "seg", client=_client(handler, "https://login.microsoftonline.com")
    )
    assert token() == "eyJ"
    assert vistos["path"] == "/tenant1/oauth2/v2.0/token"
    assert vistos["grant_type"] == "client_credentials"
    assert vistos["scope"] == "https://graph.microsoft.com/.default"


def test_microsoft_erros():
    with pytest.raises(CalendarError, match="faltando"):
        microsoft_client_credentials("", "c", "s")
    token = microsoft_client_credentials(
        "t", "c", "s", client=_client(lambda r: httpx.Response(401, json={}), "https://l")
    )
    with pytest.raises(CalendarError, match="auth HTTP 401"):
        token()
    token = microsoft_client_credentials(
        "t", "c", "s", client=_client(lambda r: httpx.Response(200, json={}), "https://l")
    )
    with pytest.raises(CalendarError, match="KeyError"):
        token()


# Fábrica
def _cfg(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def test_criar_calendario(tmp_path, chave_rsa):
    assert isinstance(criar_calendario(_cfg(calendar_provider="fake")), FakeCalendar)

    arq = tmp_path / "sa.json"
    arq.write_text(json.dumps({"client_email": "a@b", "private_key": chave_rsa[0]}))
    g = criar_calendario(_cfg(calendar_provider="google", google_service_account_file=str(arq)))
    assert isinstance(g, GoogleCalendarClient)

    o = criar_calendario(_cfg(
        calendar_provider="outlook", outlook_usuario="u@x", outlook_tenant_id="t",
        outlook_client_id="c", outlook_client_secret="s",
    ))
    assert isinstance(o, OutlookCalendarClient)


def test_criar_calendario_erros():
    with pytest.raises(CalendarError, match="GOOGLE_SERVICE_ACCOUNT_FILE"):
        criar_calendario(_cfg(calendar_provider="google"))
    with pytest.raises(ValueError, match="inválido"):
        criar_calendario(_cfg(calendar_provider="apple"))
