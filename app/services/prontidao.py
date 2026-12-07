"""Avisos de cadastro que impedem o bot de operar bem (mostrados no painel)."""
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.cripto import ChaveAusente, SegredoIlegivel
from app.services import configuracao, fatos, servicos


@dataclass(frozen=True)
class Aviso:
    texto: str
    href: str


def _ia_configurada(session: Session, tenant_id: int) -> bool:
    cfg = configuracao.obter(session, tenant_id)
    try:
        return bool(configuracao.llm_chave(cfg)) and bool(cfg.llm_modelo)
    except (SegredoIlegivel, ChaveAusente):
        return False


def avisos(session: Session, tenant_id: int) -> list[Aviso]:
    """O que falta cadastrar para o bot atender. Lista vazia = pronto."""
    lista: list[Aviso] = []
    if not _ia_configurada(session, tenant_id):
        lista.append(Aviso(
            "IA não configurada: toda conversa vai para um atendente.",
            "/painel/configuracoes/ia#chave",
        ))
    if not servicos.listar(session, tenant_id):
        lista.append(Aviso(
            "Nenhum serviço ativo cadastrado: o bot não consegue marcar horário.",
            "/painel/configuracoes/dados#servicos",
        ))
    if not fatos.obter(session, tenant_id)["endereco"]:
        lista.append(Aviso(
            "Endereço do negócio vazio: quem perguntar onde fica vai para um atendente.",
            "/painel/configuracoes/dados#endereco",
        ))
    return lista
