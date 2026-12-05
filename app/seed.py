"""Popula o FAQ de demonstração (Pizzaria Bella Massa, negócio fictício).

Idempotente: só insere perguntas que ainda não existem.
Uso: python -m app.seed
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Faq

FAQ_DEMO: list[dict[str, str]] = [
    {
        "pergunta": "Qual o horário de funcionamento?",
        "resposta": "Abrimos de terça a domingo, das 18h às 23h30. Segunda-feira fechado.",
        "palavras_chave": "horário,horario,funcionamento,abre,fecha,aberto",
    },
    {
        "pergunta": "Vocês fazem entrega?",
        "resposta": "Sim! Entregamos em até 5 km. Taxa de R$ 6,00 e tempo médio de 40 minutos.",
        "palavras_chave": "entrega,delivery,entregam,taxa,frete",
    },
    {
        "pergunta": "Quais as formas de pagamento?",
        "resposta": (
            "Pix, cartão de crédito e débito, e dinheiro. "
            "Na entrega o motoboy leva maquininha."
        ),
        "palavras_chave": "pagamento,pix,cartão,cartao,dinheiro,débito,crédito",
    },
    {
        "pergunta": "Qual o cardápio e os preços?",
        "resposta": (
            "Pizzas grandes (8 fatias) a partir de R$ 49,90. Sabores tradicionais: "
            "mussarela, calabresa, margherita e portuguesa. "
            "Cardápio completo: bellamassa.exemplo/cardapio"
        ),
        "palavras_chave": "cardápio,cardapio,preço,preco,sabores,valor,menu",
    },
    {
        "pergunta": "Tem opção sem glúten ou vegana?",
        "resposta": (
            "Temos massa sem glúten (+R$ 8,00) e pizza vegana "
            "de legumes com queijo vegetal."
        ),
        "palavras_chave": "glúten,gluten,vegana,vegano,vegetariana,lactose,restrição",
    },
    {
        "pergunta": "Posso reservar mesa?",
        "resposta": (
            "Sim, aceitamos reservas para grupos a partir de 4 pessoas. "
            "Peça um horário por aqui."
        ),
        "palavras_chave": "reserva,reservar,mesa,agendar,grupo",
    },
    {
        "pergunta": "Onde fica a pizzaria?",
        "resposta": "Rua das Oliveiras, 123, Centro. Tem estacionamento conveniado ao lado.",
        "palavras_chave": "endereço,endereco,onde,localização,localizacao,estacionamento",
    },
]


def seed_faq(session: Session) -> int:
    existentes = set(session.scalars(select(Faq.pergunta)))
    novos = [Faq(**item) for item in FAQ_DEMO if item["pergunta"] not in existentes]
    session.add_all(novos)
    session.commit()
    return len(novos)


if __name__ == "__main__":
    from app.db.session import SessionLocal

    with SessionLocal() as s:
        print(f"{seed_faq(s)} perguntas inseridas.")
