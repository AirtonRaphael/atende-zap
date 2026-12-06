from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_calendario, get_llm
from app.db.session import get_session
from app.integrations.calendario import CalendarClient
from app.llm import LLM
from app.schemas.mensagem import MensagemEntrada, MensagemSaida
from app.services import conversa

router = APIRouter(prefix="/mensagens", tags=["mensagens"])


@router.post("", response_model=MensagemSaida)
def receber(
    entrada: MensagemEntrada,
    session: Annotated[Session, Depends(get_session)],
    llm: Annotated[LLM, Depends(get_llm)],
    calendario: Annotated[CalendarClient, Depends(get_calendario)],
) -> MensagemSaida:
    """Chamado pelo n8n a cada mensagem recebida. Devolve a ação que o n8n deve executar."""
    return conversa.processar(session, llm, calendario, entrada)
