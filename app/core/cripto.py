"""Cifra simétrica (Fernet) dos segredos guardados no banco."""
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


class ChaveAusente(RuntimeError):
    """CONFIG_CHAVE não está definida."""


class SegredoIlegivel(RuntimeError):
    """O segredo foi cifrado com outra chave."""


def _fernet() -> Fernet:
    if not settings.config_chave:
        raise ChaveAusente("CONFIG_CHAVE não configurada")
    try:
        return Fernet(settings.config_chave.encode())
    except ValueError as exc:
        raise ChaveAusente("CONFIG_CHAVE inválida") from exc


def cifrar(texto: str) -> str:
    return _fernet().encrypt(texto.encode()).decode()


def decifrar(cifrado: str) -> str:
    try:
        return _fernet().decrypt(cifrado.encode()).decode()
    except InvalidToken as exc:
        raise SegredoIlegivel("segredo cifrado com outra chave") from exc
