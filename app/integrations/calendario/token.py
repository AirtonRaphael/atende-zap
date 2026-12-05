"""Tokens OAuth2 servidor-a-servidor, com cache até perto de expirar.

- Google: conta de serviço (JWT assinado com a chave privada, RFC 7523).
- Microsoft: client credentials do app registrado no Entra ID.
"""
import json
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import jwt

from app.integrations.calendario.base import CalendarError

MARGEM_SEGUNDOS = 60
GOOGLE_ESCOPO = "https://www.googleapis.com/auth/calendar"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
MS_ESCOPO = "https://graph.microsoft.com/.default"


class TokenCache:
    def __init__(self, buscar: Callable[[], tuple[str, int]], relogio=time.time) -> None:
        self._buscar = buscar
        self._relogio = relogio
        self._token: str | None = None
        self._expira_em = 0.0

    def __call__(self) -> str:
        if self._token is None or self._relogio() >= self._expira_em - MARGEM_SEGUNDOS:
            token, expira_em_s = self._buscar()
            self._token, self._expira_em = token, self._relogio() + expira_em_s
        return self._token


def _pedir_token(client: httpx.Client, url: str, dados: dict, provedor: str) -> tuple[str, int]:
    try:
        r = client.post(url, data=dados)
        r.raise_for_status()
        corpo = r.json()
        return corpo["access_token"], int(corpo.get("expires_in", 3600))
    except httpx.HTTPStatusError as e:
        raise CalendarError(f"{provedor}: auth HTTP {e.response.status_code}") from e
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise CalendarError(f"{provedor}: auth falhou ({type(e).__name__})") from e


def google_conta_servico(
    info: dict, client: httpx.Client | None = None, relogio=time.time
) -> TokenCache:
    """`info` = JSON da conta de serviço (client_email, private_key, token_uri)."""
    try:
        email, chave = info["client_email"], info["private_key"]
    except KeyError as e:
        raise CalendarError("google: JSON da conta de serviço incompleto") from e
    token_uri = info.get("token_uri", GOOGLE_TOKEN_URI)
    http = client or httpx.Client(timeout=15)

    def buscar() -> tuple[str, int]:
        agora = int(relogio())
        assertion = jwt.encode(
            {"iss": email, "scope": GOOGLE_ESCOPO, "aud": token_uri,
             "iat": agora, "exp": agora + 3600},
            chave,
            algorithm="RS256",
        )
        return _pedir_token(
            http, token_uri,
            {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
            "google",
        )

    return TokenCache(buscar, relogio)


def google_de_arquivo(caminho: str) -> TokenCache:
    try:
        info = json.loads(Path(caminho).read_text())
    except (OSError, ValueError) as e:
        raise CalendarError(f"google: não li a conta de serviço ({type(e).__name__})") from e
    return google_conta_servico(info)


def microsoft_client_credentials(
    tenant_id: str, client_id: str, client_secret: str,
    client: httpx.Client | None = None, relogio=time.time,
) -> TokenCache:
    if not (tenant_id and client_id and client_secret):
        raise CalendarError("outlook: OUTLOOK_TENANT_ID/CLIENT_ID/CLIENT_SECRET faltando")
    http = client or httpx.Client(timeout=15)
    url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"

    def buscar() -> tuple[str, int]:
        return _pedir_token(
            http, url,
            {"grant_type": "client_credentials", "client_id": client_id,
             "client_secret": client_secret, "scope": MS_ESCOPO},
            "outlook",
        )

    return TokenCache(buscar, relogio)
