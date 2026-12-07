"""Parâmetros da agenda como valor explícito, em vez de serviço lendo `settings` direto.

`daqui_de_settings()` dá o padrão atual (variáveis de ambiente). Toda função que aceita
`parametros=None` usa esse padrão quando omitido: compatível com os chamadores atuais.
"""
from dataclasses import dataclass

from app.core.config import settings


@dataclass(frozen=True)
class ParametrosAgenda:
    fuso: str
    duracao_min: int
    passo_min: int
    max_dias: int


def daqui_de_settings() -> ParametrosAgenda:
    return ParametrosAgenda(
        fuso=settings.agenda_fuso,
        duracao_min=settings.agenda_duracao_min,
        passo_min=settings.agenda_passo_min,
        max_dias=settings.agenda_max_dias,
    )
