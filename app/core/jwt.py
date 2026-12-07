import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.core.config import settings

ALGORITMO = "HS256"
ACCESS_EXPIRA_MIN = 30
REFRESH_EXPIRA_DIAS = 7


class TokenInvalido(Exception):
    pass


def _gerar(usuario: Any, tipo: str, expira_em: timedelta) -> str:
    agora = datetime.now(UTC)
    claims = {
        "sub": str(usuario.id),
        "role": usuario.role.value,
        "tenant_id": usuario.tenant_id,
        "type": tipo,
        "iat": agora,
        "exp": agora + expira_em,
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(claims, settings.jwt_chave, algorithm=ALGORITMO)


def gerar_access_token(usuario: Any) -> str:
    return _gerar(usuario, "access", timedelta(minutes=ACCESS_EXPIRA_MIN))


def gerar_refresh_token(usuario: Any) -> str:
    return _gerar(usuario, "refresh", timedelta(days=REFRESH_EXPIRA_DIAS))


def decodificar(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_chave, algorithms=[ALGORITMO])
    except jwt.PyJWTError as exc:
        raise TokenInvalido(str(exc)) from exc
