"""Horário de funcionamento: fonte única (banco), usada pela agenda e pelo prompt do bot.

`AGENDA_ABRE/FECHA/DIAS/DURACAO_MIN` do .env só dão o valor inicial (linha nova ou migração).
"""
import json
import re
from dataclasses import dataclass
from datetime import time

from sqlalchemy.orm import Session

from app.core.config import settings

NOMES_DIAS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
DURACAO_MIN = 15
DURACAO_MAX = 480
_HHMM = re.compile(r"(\d{1,2}):(\d{2})")


class HorarioInvalidoConfig(ValueError):
    """Horário de funcionamento rejeitado; a mensagem é em português e segura para exibir."""


@dataclass(frozen=True)
class Horario:
    dias: dict[int, tuple[time, time] | None]  # 0=segunda ... 6=domingo; None = fechado
    duracao_min: int

    def abertos(self) -> list[int]:
        return [d for d in range(7) if self.dias.get(d)]


def _hora(valor: str | time, dia: int) -> time:
    if isinstance(valor, time):
        return valor.replace(second=0, microsecond=0)
    achou = _HHMM.fullmatch((valor or "").strip())
    if achou:
        h, m = int(achou[1]), int(achou[2])
        if h < 24 and m < 60:
            return time(h, m)
    raise HorarioInvalidoConfig(f"{NOMES_DIAS[dia].capitalize()}: use o formato HH:MM.")


def padrao_dias() -> dict[int, tuple[time, time] | None]:
    """Valor inicial vindo do .env."""
    abre, fecha = (_hora(v, 0) for v in (settings.agenda_abre, settings.agenda_fecha))
    abertos = {int(d) for d in settings.agenda_dias.split(",") if d.strip().isdigit()}
    return {d: (abre, fecha) if d in abertos else None for d in range(7)}


def padrao_duracao() -> int:
    return settings.agenda_duracao_min


def _serializar(dias: dict[int, tuple[time, time] | None]) -> str:
    return json.dumps(
        {
            str(d): ([v[0].strftime("%H:%M"), v[1].strftime("%H:%M")] if v else None)
            for d, v in sorted(dias.items())
        }
    )


def padrao_json() -> str:
    return _serializar(padrao_dias())


def _ler(texto: str) -> dict[int, tuple[time, time] | None]:
    bruto = json.loads(texto)
    dias: dict[int, tuple[time, time] | None] = {}
    for d in range(7):
        v = bruto.get(str(d))
        dias[d] = (_hora(v[0], d), _hora(v[1], d)) if v else None
    return dias


def obter(session: Session) -> Horario:
    from app.services import configuracao  # import tardio: configuracao usa os padrões daqui

    cfg = configuracao.obter(session)
    try:
        dias = _ler(cfg.horario_json)
    except (ValueError, TypeError, AttributeError, IndexError):  # vazio ou corrompido
        dias = padrao_dias()
    return Horario(dias=dias, duracao_min=cfg.agenda_duracao_min or padrao_duracao())


def salvar(
    session: Session,
    dias: dict[int, tuple[str | time, str | time] | None],
    duracao_min: int,
) -> Horario:
    """Valida e grava (commit único). Levanta `HorarioInvalidoConfig` sem gravar nada."""
    from app.services import configuracao

    if not isinstance(duracao_min, int) or not DURACAO_MIN <= duracao_min <= DURACAO_MAX:
        raise HorarioInvalidoConfig(
            f"Duração do atendimento: informe de {DURACAO_MIN} a {DURACAO_MAX} minutos."
        )
    limpo: dict[int, tuple[time, time] | None] = {}
    for d in range(7):
        v = dias.get(d)
        if not v:
            limpo[d] = None
            continue
        abre, fecha = _hora(v[0], d), _hora(v[1], d)
        if abre >= fecha:
            raise HorarioInvalidoConfig(
                f"{NOMES_DIAS[d].capitalize()}: o horário de abrir deve ser antes do de fechar."
            )
        limpo[d] = (abre, fecha)
    if not any(limpo.values()):
        raise HorarioInvalidoConfig("Marque ao menos um dia como aberto.")
    cfg = configuracao.obter(session)
    cfg.horario_json = _serializar(limpo)
    cfg.agenda_duracao_min = duracao_min
    session.commit()
    return Horario(dias=limpo, duracao_min=duracao_min)


def _fmt(t: time) -> str:
    return f"{t.hour}h" if t.minute == 0 else f"{t.hour}h{t.minute:02d}"


def _nome_grupo(dias: list[int]) -> str:
    if len(dias) == 1:
        return NOMES_DIAS[dias[0]]
    if len(dias) == 2:
        return f"{NOMES_DIAS[dias[0]]} e {NOMES_DIAS[dias[1]]}"
    return f"{NOMES_DIAS[dias[0]]} a {NOMES_DIAS[dias[-1]]}"


def descrever(h: Horario) -> str:
    """Texto do prompt. Determinístico: só muda quando o dono edita o horário."""
    grupos: list[tuple[list[int], tuple[time, time] | None]] = []
    for d in range(7):
        v = h.dias.get(d)
        if grupos and grupos[-1][1] == v:
            grupos[-1][0].append(d)
        else:
            grupos.append(([d], v))
    partes = [
        f"{_nome_grupo(ds)}: fechado" if v is None
        else f"{_nome_grupo(ds)}, das {_fmt(v[0])} às {_fmt(v[1])}"
        for ds, v in grupos
    ]
    return (
        f"Horário de funcionamento: {'; '.join(partes)}. "
        f"Cada atendimento dura {h.duracao_min} minutos."
    )
