"""Ferramentas do agente: schemas (formato OpenAI) e execução segura.

O telefone nunca é argumento: o agendamento é sempre do cliente da conversa.
Toda falha vira {"erro": ...}; `executar` nunca levanta. Erro inesperado desfaz a
transação aberta (a mensagem do cliente já foi gravada por `conversa.processar`).
"""
import difflib
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.calendario import CalendarClient, CalendarError
from app.llm import ChamadaFerramenta
from app.services import conhecimento, horario, servicos
from app.services.agenda import (
    HorarioIndisponivel,
    HorarioInvalido,
    agendar,
    como_utc,
    horarios_livres,
    motivo_sem_horarios,
)

log = logging.getLogger(__name__)


@dataclass
class Contexto:
    session: Session
    calendario: CalendarClient
    telefone: str
    nome: str | None
    agora: datetime
    transferir: bool = False
    agendado: datetime | None = None  # início (fuso da agenda) do horário marcado nesta vez


def _ferramenta(nome: str, descricao: str, props: dict, obrigatorios: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": nome,
            "description": descricao,
            "parameters": {
                "type": "object",
                "properties": props,
                "required": obrigatorios,
            },
        },
    }


_SERVICO = {
    "type": "string",
    "description": "Nome do serviço, exatamente como na lista de serviços",
}

FERRAMENTAS: list[dict] = [
    _ferramenta(
        "consultar_horarios",
        "Lista os horários livres para agendar um serviço (a duração vem do cadastro), em um dia. "
        "Se vier vazio, o resultado traz o 'motivo' (e, para dia fechado, os 'dias_abertos').",
        {
            "data": {"type": "string", "description": "Dia no formato AAAA-MM-DD"},
            "servico": _SERVICO,
        },
        ["data", "servico"],
    ),
    _ferramenta(
        "agendar",
        "Agenda um serviço do cadastro para o cliente desta conversa.",
        {
            "data_hora": {
                "type": "string",
                "description": "AAAA-MM-DDTHH:MM, horário local",
            },
            "servico": _SERVICO,
            "nome": {"type": "string", "description": "Nome do cliente"},
        },
        ["data_hora", "servico"],
    ),
    _ferramenta(
        "transferir_para_humano",
        "Transfere a conversa para um atendente humano.",
        {"motivo": {"type": "string", "description": "Motivo da transferência"}},
        ["motivo"],
    ),
    _ferramenta(
        "consultar_informacoes",
        "Abre um assunto do índice de informações do negócio e devolve o que está cadastrado.",
        {
            "caminho": {
                "type": "string",
                "description": "Caminho do assunto no índice, ex.: Serviços > Limpeza de pele",
            }
        },
        ["caminho"],
    ),
]


class _ArgumentoInvalido(Exception):
    pass


def _texto(args: dict, chave: str) -> str:
    valor = args.get(chave)
    if not isinstance(valor, str) or not valor.strip():
        raise _ArgumentoInvalido(f"Informe '{chave}'")
    return valor.strip()


class _ServicoNaoEncontrado(Exception):
    """O modelo errou o nome do serviço: vira resposta da ferramenta, não falha."""

    def __init__(self, nomes: list[str]) -> None:
        self.nomes = nomes


def _servico(ctx: Contexto, args: dict) -> servicos.Servico:
    nome = _texto(args, "servico")
    achado = servicos.buscar(ctx.session, nome)
    if achado is None:
        proximos = servicos.sugestoes(ctx.session, nome)
        raise _ServicoNaoEncontrado(proximos or [s.nome for s in servicos.listar(ctx.session)])
    return achado


def _consultar(ctx: Contexto, args: dict) -> dict:
    try:
        dia = date.fromisoformat(_texto(args, "data"))
    except ValueError:
        raise _ArgumentoInvalido("Data inválida, use AAAA-MM-DD") from None
    servico = _servico(ctx, args)
    duracao = servico.duracao_min
    livres = horarios_livres(ctx.session, ctx.calendario, dia, duracao, agora=ctx.agora)
    resposta: dict = {
        "data": dia.isoformat(), "servico": servico.nome, "duracao_min": duracao,
        "livres": [h.strftime("%H:%M") for h in livres],
    }
    if not livres:
        # sem isto o modelo vê só "[]" e diz "verifiquei e não há horários" até para dia fechado
        motivo = motivo_sem_horarios(
            ctx.session, ctx.calendario, dia, ctx.agora, livres=livres, duracao_min=duracao
        )
        resposta["motivo"] = motivo or "sem vagas"
        if motivo == "dia fechado":
            abertos = horario.obter(ctx.session).abertos()
            resposta["dias_abertos"] = [horario.NOMES_DIAS[d] for d in abertos]
    return resposta


def _agendar(ctx: Contexto, args: dict) -> dict:
    try:
        inicio = datetime.strptime(_texto(args, "data_hora"), "%Y-%m-%dT%H:%M")
    except ValueError:
        raise _ArgumentoInvalido("Data e hora inválidas, use AAAA-MM-DDTHH:MM") from None
    servico = _servico(ctx, args)
    inicio = inicio.replace(tzinfo=ZoneInfo(settings.agenda_fuso))
    nome = args.get("nome")
    nome = nome.strip() if isinstance(nome, str) and nome.strip() else ctx.nome
    # a idempotência (pedido repetido do mesmo cliente) é de `agenda.agendar`
    reserva = agendar(
        ctx.session, ctx.calendario, ctx.telefone, inicio, nome=nome,
        duracao_min=servico.duracao_min, servico=servico.nome, agora=ctx.agora,
    )
    ag = reserva.agendamento
    ctx.agendado = inicio
    fuso = ZoneInfo(settings.agenda_fuso)
    fim = como_utc(ag.fim).astimezone(fuso)
    resposta: dict = {
        "ok": True, "inicio": inicio.strftime("%d/%m/%Y às %H:%M"), "fim": fim.strftime("%H:%M"),
        "servico": ag.servico or servico.nome,
        "duracao_min": int((como_utc(ag.fim) - como_utc(ag.inicio)).total_seconds() // 60),
    }
    if not reserva.criado:  # o modelo repetiu o pedido: confirma a reserva que já existe
        resposta["ja_agendado"] = True
    return resposta


def _transferir(ctx: Contexto, args: dict) -> dict:
    ctx.transferir = True
    return {"ok": True}


CAMINHOS_PROXIMOS = 5


def _consultar_informacoes(ctx: Contexto, args: dict) -> dict:
    caminho = _texto(args, "caminho")
    arvore = conhecimento.ler(ctx.session, conhecimento.PUBLICADO)
    no = conhecimento.abrir(arvore, caminho)
    todos = conhecimento.caminhos(arvore)
    por_normalizado = {conhecimento.normalizar(c): c for c in todos}
    if no is None:
        proximos = difflib.get_close_matches(
            conhecimento.normalizar(caminho), list(por_normalizado), n=CAMINHOS_PROXIMOS,
            cutoff=0.4,
        )
        return {
            "erro": "Assunto não encontrado",
            "caminhos_proximos": [por_normalizado[p] for p in proximos],
        }
    partes = [p.strip() for p in caminho.split(conhecimento.SEPARADOR.strip()) if p.strip()]
    normal = conhecimento.SEPARADOR.join(conhecimento.normalizar(p) for p in partes)
    canonico = por_normalizado.get(normal, caminho)
    return {
        "caminho": canonico,
        "conteudo": no.conteudo,
        "subtopicos": [canonico + conhecimento.SEPARADOR + f.titulo for f in no.filhos],
    }


_EXECUTORES = {
    "consultar_horarios": _consultar,
    "agendar": _agendar,
    "transferir_para_humano": _transferir,
    "consultar_informacoes": _consultar_informacoes,
}


def _json(dado: dict) -> str:
    return json.dumps(dado, ensure_ascii=False)


def executar(ctx: Contexto, chamada: ChamadaFerramenta) -> str:
    funcao = _EXECUTORES.get(chamada.nome)
    if funcao is None:
        return _json({"erro": "Ferramenta desconhecida"})
    args = chamada.argumentos if isinstance(chamada.argumentos, dict) else {}
    try:
        return _json(funcao(ctx, args))
    except _ArgumentoInvalido as e:
        return _json({"erro": str(e)})
    except _ServicoNaoEncontrado as e:
        return _json({"erro": "Serviço não encontrado", "servicos": e.nomes})
    except (HorarioInvalido, HorarioIndisponivel) as e:
        return _json({"erro": str(e)})
    except CalendarError:
        log.warning("ferramenta %s: CalendarError", chamada.nome)
        return _json({"erro": "Agenda indisponível agora"})
    except Exception as e:  # nunca vaza para o loop do agente
        log.error("ferramenta %s falhou: %s", chamada.nome, type(e).__name__)
        # erro de banco deixa a sessão pendente de rollback: sem isso a resposta não grava
        ctx.session.rollback()
        return _json({"erro": "Não foi possível concluir a ação"})
