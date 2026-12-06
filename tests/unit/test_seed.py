from sqlalchemy import func, select

from app.models import Configuracao
from app.seed import seed


def test_seed_garante_configuracao_e_e_idempotente(session):
    seed(session)
    seed(session)
    assert session.scalar(select(func.count()).select_from(Configuracao)) == 1
