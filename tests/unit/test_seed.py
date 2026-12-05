from sqlalchemy import func, select

from app.models import Faq
from app.seed import FAQ_DEMO, seed_faq


def test_seed_idempotente(session):
    assert seed_faq(session) == len(FAQ_DEMO)
    assert seed_faq(session) == 0
    assert session.scalar(select(func.count()).select_from(Faq)) == len(FAQ_DEMO)
