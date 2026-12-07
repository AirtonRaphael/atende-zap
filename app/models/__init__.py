from app.models.agendamento import Agendamento
from app.models.aprendizado import Aprendizado
from app.models.cliente import Cliente
from app.models.configuracao import Configuracao
from app.models.conhecimento import NoConhecimento
from app.models.conversa import Conversa
from app.models.mensagem import Mensagem
from app.models.servico import Servico

__all__ = [
    "Agendamento", "Aprendizado", "Cliente", "Configuracao", "Conversa", "Mensagem",
    "NoConhecimento", "Servico",
]
