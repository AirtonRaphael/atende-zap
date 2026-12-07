from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_calendario, get_llm_webhook, get_tenant_por_slug
from app.db.session import get_session
from app.integrations.calendario import CalendarClient
from app.llm import LLM
from app.models.tenant import StatusTenant, Tenant
from app.schemas.mensagem import Acao, MensagemEntrada, MensagemSaida
from app.services import conversa

router = APIRouter(prefix="/mensagens", tags=["mensagens"])


@router.post("/{tenant_slug}", response_model=MensagemSaida)
def receber(
    entrada: MensagemEntrada,
    session: Annotated[Session, Depends(get_session)],
    tenant: Annotated[Tenant, Depends(get_tenant_por_slug)],
    llm: Annotated[LLM, Depends(get_llm_webhook)],
    calendario: Annotated[CalendarClient, Depends(get_calendario)],
) -> MensagemSaida:
    """Chamado pelo n8n a cada mensagem recebida. Devolve a ação que o n8n deve executar.

    Tenant suspenso: devolve 200 "ignorar" (silencioso) — a Meta não pode receber erro aqui,
    ou reenvia a mensagem em loop.
    """
    if tenant.status == StatusTenant.suspenso:
        return MensagemSaida(acao=Acao.ignorar, telefone=entrada.telefone)
    return conversa.processar(session, tenant.id, llm, calendario, entrada)
