"""Suspende tenants cujo trial venceu e lista os que vencem em 1 dia.

Uso: python -m app.scripts.verificar_trials
Pensado para rodar uma vez por dia via cron do host (ver docs/deploy.md); imprime o
resultado no stdout para o cron capturar em log.
"""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.tenant import StatusTenant, Tenant
from app.services import tenants


def executar(session: Session) -> dict[str, list[Tenant]]:
    hoje = date.today()
    em_trial = session.scalars(select(Tenant).where(Tenant.status == StatusTenant.trial)).all()
    suspensos: list[Tenant] = []
    vencendo: list[Tenant] = []
    for tenant in em_trial:
        expira = tenants.trial_expira_em(tenant)
        if expira is None:
            continue
        if expira < hoje:
            tenants.mudar_status(session, tenant.id, StatusTenant.suspenso)
            suspensos.append(tenant)
        elif (expira - hoje).days == 1:
            vencendo.append(tenant)
    return {"suspensos": suspensos, "vencendo": vencendo}


if __name__ == "__main__":
    from app.db.session import SessionLocal

    with SessionLocal() as s:
        resultado = executar(s)
        s.commit()
        if resultado["suspensos"]:
            print("Trials suspensos:")
            for t in resultado["suspensos"]:
                print(f"  - {t.slug} ({t.nome})")
        else:
            print("Nenhum trial suspenso.")
        if resultado["vencendo"]:
            print("Trials vencendo em 1 dia:")
            for t in resultado["vencendo"]:
                print(f"  - {t.slug} ({t.nome})")
        else:
            print("Nenhum trial vencendo em 1 dia.")
