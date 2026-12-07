"""Guarda determinística contra números inventados na resposta do bot (sem chamar o LLM).

Cada grupo de dígitos da resposta ("13:30" -> 13, 30; "R$ 1.200,50" -> 1, 200, 50;
"08/12/2026" -> 8, 12, 2026) precisa aparecer, como número inteiro, nas fontes (informações do
negócio no prompt, resultados das ferramentas, conversa, data atual), ou ser um dígito só, ou
ser parte (dia, mês, ano) de uma data entre ontem e daqui a `JANELA_DIAS_FUTURO` dias.

Limites: só números são conferidos. Um nome de rua inventado sem dígitos, um serviço que não
existe ou um preço escrito por extenso não são pegos; um número que coincide com outro número
legítimo das fontes também passa. É uma rede de segurança, não uma garantia.
"""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.config import settings

JANELA_DIAS_FUTURO = 60
_DIGITOS = re.compile(r"\d+")


def _grupos(texto: str) -> list[str]:
    return _DIGITOS.findall(texto)


def _partes_de_datas(agora: datetime) -> set[int]:
    hoje: date = agora.astimezone(ZoneInfo(settings.agenda_fuso)).date()
    partes: set[int] = set()
    for delta in range(-1, JANELA_DIAS_FUTURO + 1):
        d = hoje + timedelta(days=delta)
        partes.update((d.day, d.month, d.year))
    return partes


def numeros_sem_fundamento(resposta: str, fontes: list[str], agora: datetime) -> list[str]:
    """Grupos de dígitos da resposta sem respaldo nas fontes (lista vazia = tudo fundamentado)."""
    conhecidos = {int(g) for fonte in fontes for g in _grupos(fonte)}
    conhecidos |= _partes_de_datas(agora)
    return [g for g in _grupos(resposta) if len(g) > 1 and int(g) not in conhecidos]
