"""Leituras e gravações da tela de conversas do painel."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Cliente, Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.models.mensagem import Direcao, Origem

BARRA_MAX = 40  # conversas na barra lateral
FILTROS = ("todas", "humano", "bot", "fechada")


def normalizar_filtro(valor: str | None) -> str:
    """Só aceita os valores conhecidos; qualquer outra coisa vira "todas"."""
    return valor if valor in FILTROS else "todas"


def barra_lateral(session: Session, tenant_id: int, filtro: str = "todas") -> list[dict]:
    """Conversas mais recentes (do filtro) para a barra lateral."""
    stmt = (
        select(Conversa, Cliente)
        .join(Cliente, Cliente.id == Conversa.cliente_id)
        .where(Conversa.tenant_id == tenant_id)
        .order_by(Conversa.atualizada_em.desc(), Conversa.id.desc())
        .limit(BARRA_MAX)
    )
    if filtro != "todas":
        stmt = stmt.where(Conversa.status == StatusConversa(filtro))
    return [{"conversa": c, "cliente": cli} for c, cli in session.execute(stmt)]


def contagens(session: Session, tenant_id: int) -> dict[str, int]:
    linhas = session.execute(
        select(Conversa.status, func.count())
        .where(Conversa.tenant_id == tenant_id)
        .group_by(Conversa.status)
    )
    contagem = {s.value: 0 for s in StatusConversa}
    contagem.update({st.value: n for st, n in linhas})
    contagem["todas"] = sum(contagem.values())
    return contagem


def registrar_mensagem_humana(
    session: Session, tenant_id: int, conversa: Conversa, texto: str, wa_message_id: str
) -> Mensagem:
    """Grava a resposta do atendente (já enviada pela Meta). Não confirma: a rota confirma."""
    mensagem = Mensagem(
        tenant_id=tenant_id,
        conversa_id=conversa.id,
        direcao=Direcao.saida,
        origem=Origem.humano,
        texto=texto,
        wa_message_id=wa_message_id,
    )
    session.add(mensagem)
    conversa.atualizada_em = func.now()
    return mensagem
