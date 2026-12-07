from datetime import UTC, datetime, timedelta

import jwt as pyjwt
import pytest

from app.core import jwt as modulo_jwt
from app.core.jwt import TokenInvalido, decodificar, gerar_access_token, gerar_refresh_token


class UsuarioFake:
    def __init__(self, id, role, tenant_id=None):
        self.id = id
        self.role = _Role(role)
        self.tenant_id = tenant_id


class _Role:
    def __init__(self, valor):
        self.value = valor


@pytest.fixture(autouse=True)
def _chave(monkeypatch):
    monkeypatch.setattr(modulo_jwt.settings, "jwt_chave", "chave-de-teste")


def test_gerar_e_decodificar_access_token_de_assinante():
    usuario = UsuarioFake(id=7, role="assinante", tenant_id=3)
    token = gerar_access_token(usuario)
    claims = decodificar(token)
    assert claims["sub"] == "7"
    assert claims["role"] == "assinante"
    assert claims["tenant_id"] == 3
    assert claims["type"] == "access"


def test_gerar_access_token_de_admin_tem_tenant_id_none():
    usuario = UsuarioFake(id=1, role="admin", tenant_id=None)
    token = gerar_access_token(usuario)
    claims = decodificar(token)
    assert claims["tenant_id"] is None


def test_gerar_refresh_token_tem_type_refresh():
    usuario = UsuarioFake(id=7, role="assinante", tenant_id=3)
    token = gerar_refresh_token(usuario)
    claims = decodificar(token)
    assert claims["type"] == "refresh"


def test_decodificar_token_expirado_levanta_token_invalido():
    agora = datetime.now(UTC)
    claims = {
        "sub": "7", "role": "assinante", "tenant_id": 3, "type": "access",
        "iat": agora - timedelta(hours=1), "exp": agora - timedelta(minutes=1), "jti": "x",
    }
    token = pyjwt.encode(claims, "chave-de-teste", algorithm="HS256")
    with pytest.raises(TokenInvalido):
        decodificar(token)


def test_decodificar_token_com_assinatura_errada_levanta_token_invalido():
    usuario = UsuarioFake(id=7, role="assinante", tenant_id=3)
    token = gerar_access_token(usuario)
    with pytest.raises(TokenInvalido):
        modulo_jwt.settings.jwt_chave = "outra-chave"
        decodificar(token)
