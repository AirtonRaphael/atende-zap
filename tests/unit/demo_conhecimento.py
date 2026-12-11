"""Conhecimento de demonstração (Pizzaria Bella Massa) para os testes."""
from sqlalchemy.orm import Session

from app.services import conhecimento
from app.services.conhecimento import No

DEMO = [
    No("Horário de funcionamento", "Abrimos de terça a domingo, das 18h às 23h30."),
    No("Entrega", "Entregamos em até 5 km. Taxa de R$ 6,00.", [No("Pagamento", "Pix e cartão.")]),
    No("Endereço", "Rua das Oliveiras, 123, Centro."),
]


def publicar_demo(session: Session, tenant_id: int) -> None:
    conhecimento.substituir(session, tenant_id, conhecimento.PUBLICADO, DEMO)
    session.commit()
