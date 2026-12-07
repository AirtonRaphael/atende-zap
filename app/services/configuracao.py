"""Configuração única do negócio/WhatsApp, com segredos cifrados."""
import secrets
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.cripto import ChaveAusente, SegredoIlegivel, cifrar, decifrar
from app.models.configuracao import Configuracao
from app.services import horario


class ChaveDoNovoProvedor(ValueError):
    """Trocou o provedor de IA sem informar a chave dele (a antiga iria para outra empresa)."""


@dataclass
class Alteracao:
    """Campos None = não mexer; segredos "" também = não mexer."""

    negocio_nome: str | None = None
    atendente_telefone: str | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_waba_id: str | None = None
    whatsapp_token: str | None = None
    whatsapp_app_secret: str | None = None
    llm_provedor: str | None = None
    llm_modelo: str | None = None
    llm_chave: str | None = None


def obter(session: Session, tenant_id: int) -> Configuracao:
    cfg = session.scalar(select(Configuracao).where(Configuracao.tenant_id == tenant_id))
    if cfg is None:
        cfg = Configuracao(
            tenant_id=tenant_id,
            negocio_nome="Meu negócio",
            whatsapp_verify_token=secrets.token_urlsafe(18),
            horario_json=horario.padrao_json(),
        )
        session.add(cfg)
        try:
            session.commit()
        except IntegrityError:  # outra requisição criou a linha primeiro
            session.rollback()
            cfg = session.scalar(select(Configuracao).where(Configuracao.tenant_id == tenant_id))
    return cfg


def atualizar(session: Session, tenant_id: int, alt: Alteracao) -> Configuracao:
    """Grava a alteração. Levanta `ChaveDoNovoProvedor` (sem gravar nada) se o provedor
    de IA muda, há chave guardada e nenhuma nova foi informada."""
    cfg = obter(session, tenant_id)
    novo_provedor = (alt.llm_provedor or "").strip()
    nova_chave = (alt.llm_chave or "").strip()
    if (
        novo_provedor
        and novo_provedor != cfg.llm_provedor
        and cfg.llm_chave_cifrada
        and not nova_chave
    ):
        raise ChaveDoNovoProvedor("Informe a chave de API do novo provedor.")
    for campo in (
        "negocio_nome",
        "atendente_telefone",
        "whatsapp_phone_number_id",
        "whatsapp_waba_id",
        "llm_provedor",
        "llm_modelo",
    ):
        valor = getattr(alt, campo)
        if valor is not None:
            setattr(cfg, campo, valor.strip())
    try:
        if alt.whatsapp_token and alt.whatsapp_token.strip():
            cfg.whatsapp_token_cifrado = cifrar(alt.whatsapp_token.strip())
        if alt.whatsapp_app_secret and alt.whatsapp_app_secret.strip():
            cfg.whatsapp_app_secret_cifrado = cifrar(alt.whatsapp_app_secret.strip())
        if alt.llm_chave and alt.llm_chave.strip():
            cfg.llm_chave_cifrada = cifrar(alt.llm_chave.strip())
    except ChaveAusente:
        raise  # nada foi confirmado: a rota não chama commit() quando isto propaga
    return cfg


def token(cfg: Configuracao) -> str:
    return decifrar(cfg.whatsapp_token_cifrado) if cfg.whatsapp_token_cifrado else ""


def app_secret(cfg: Configuracao) -> str:
    return (
        decifrar(cfg.whatsapp_app_secret_cifrado) if cfg.whatsapp_app_secret_cifrado else ""
    )


def llm_chave(cfg: Configuracao) -> str:
    return decifrar(cfg.llm_chave_cifrada) if cfg.llm_chave_cifrada else ""


def mascarar(segredo_cifrado: str) -> str:
    if not segredo_cifrado:
        return ""
    try:
        return "…" + decifrar(segredo_cifrado)[-4:]
    except (SegredoIlegivel, ChaveAusente):
        return "ilegível"
