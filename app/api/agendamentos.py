from datetime import UTC, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.api.deps import exigir_tenant_ativo_slug, get_calendario
from app.core.config import settings
from app.db.session import get_session
from app.integrations.calendario import CalendarClient, CalendarError
from app.models import Agendamento, Cliente
from app.models.tenant import Tenant
from app.schemas.agendamento import AgendamentoEntrada, AgendamentoOut
from app.services import agenda

router = APIRouter(prefix="/agendamentos", tags=["agendamentos"])
SessionDep = Annotated[Session, Depends(get_session)]
TenantDep = Annotated[Tenant, Depends(exigir_tenant_ativo_slug)]


def _out(a: Agendamento, c: Cliente) -> AgendamentoOut:
    fuso = ZoneInfo(settings.agenda_fuso)
    return AgendamentoOut(
        id=a.id, telefone=c.telefone, nome=c.nome, provedor=a.provedor, evento_id=a.evento_id,
        inicio=agenda.como_utc(a.inicio).astimezone(fuso),
        fim=agenda.como_utc(a.fim).astimezone(fuso),
        status=a.status, servico=a.servico,
    )


@router.post("/{tenant_slug}", response_model=AgendamentoOut, status_code=status.HTTP_201_CREATED)
def criar(
    dados: AgendamentoEntrada,
    session: SessionDep,
    tenant: TenantDep,
    calendario: Annotated[CalendarClient, Depends(get_calendario)],
) -> AgendamentoOut:
    """Idempotente: o mesmo cliente pedindo o mesmo intervalo de novo recebe a reserva que já
    existe (também 201); mesmo início com outra duração é 409."""
    try:
        reserva = agenda.agendar(
            session, tenant.id, calendario, dados.telefone, dados.inicio, dados.nome,
            dados.duracao_min,
        )
    except agenda.HorarioInvalido as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    except agenda.HorarioIndisponivel as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    except CalendarError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Agenda indisponível") from e
    return _out(reserva.agendamento, reserva.cliente)


@router.get("/{tenant_slug}", response_model=list[AgendamentoOut])
def listar(
    session: SessionDep, tenant: TenantDep, telefone: str | None = None,
    a_partir: AwareDatetime | None = None,
) -> list[AgendamentoOut]:
    """Por padrão, só os futuros."""
    inicio = a_partir or datetime.now(UTC)
    return [_out(a, c) for a, c in agenda.listar(session, tenant.id, telefone, inicio)]
