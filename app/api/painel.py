"""Painel web do atendente: lista de conversas, histórico e devolver para o bot.

As telas de Configurações ficam em `painel_config`; o layout (barra lateral) é comum."""
import logging
import re
import secrets
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import criar_whatsapp, get_llm, get_whatsapp_http
from app.core.config import settings
from app.db.session import get_session
from app.integrations.whatsapp import WhatsAppError
from app.llm import LLM
from app.models import Aprendizado, Cliente, Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.models.mensagem import Direcao, Origem
from app.services import aprendizado, configuracao, handoff, prontidao

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")
STATIC_DIR = Path(__file__).parent.parent / "static"


def versao_estatica(nome: str) -> int:
    """Data de modificação do arquivo estático: vai na URL (?v=) para o navegador não
    reaproveitar CSS/JS antigo depois de uma atualização."""
    try:
        return int((STATIC_DIR / nome).stat().st_mtime)
    except OSError:
        return 0


templates.env.globals["versao_estatica"] = versao_estatica
basic = HTTPBasic(realm="Painel")


def autenticar(cred: Annotated[HTTPBasicCredentials, Depends(basic)]) -> str:
    senha = settings.painel_senha
    ok = bool(senha) and (
        secrets.compare_digest(cred.username.encode(), settings.painel_usuario.encode())
        & secrets.compare_digest(cred.password.encode(), senha.encode())
    )
    if not ok:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Credenciais inválidas",
            headers={"WWW-Authenticate": 'Basic realm="Painel"'},
        )
    return cred.username


def _origem(url: str) -> str:
    partes = urlsplit(url)
    return f"{partes.scheme}://{partes.netloc}".lower() if partes.scheme and partes.netloc else ""


def proteger_csrf(request: Request) -> None:
    """O HTTP Basic é reenviado pelo navegador em qualquer site: barra POST vindo de outra origem.

    Sem Origin nem Referer (curl, testes) a requisição passa; o navegador sempre manda um deles.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    enviado = request.headers.get("origin") or request.headers.get("referer")
    if enviado is None:
        return
    permitidas = {_origem(str(request.url)), _origem(settings.painel_url)}
    if _origem(enviado) not in permitidas:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Origem não permitida")


router = APIRouter(
    prefix="/painel", tags=["painel"], dependencies=[Depends(autenticar), Depends(proteger_csrf)]
)
SessionDep = Annotated[Session, Depends(get_session)]


BARRA_MAX = 40  # conversas na barra lateral
FILTROS = ("todas", "humano", "bot", "fechada")
COOKIE_FILTRO = "filtro_barra"


def normalizar_filtro(valor: str | None) -> str:
    """Só aceita os valores conhecidos; qualquer outra coisa vira "todas"."""
    return valor if valor in FILTROS else "todas"


def filtro_da_requisicao(request: Request, status: str | None = None) -> str:
    """O parâmetro `status` (se enviado) vale mais que o cookie; ambos são validados."""
    if status is not None:
        return normalizar_filtro(status)
    return normalizar_filtro(request.cookies.get(COOKIE_FILTRO))


def barra_lateral(session: Session, filtro: str = "todas") -> list[dict]:
    """Conversas mais recentes (do filtro) para a barra lateral."""
    stmt = (
        select(Conversa, Cliente)
        .join(Cliente, Cliente.id == Conversa.cliente_id)
        .order_by(Conversa.atualizada_em.desc(), Conversa.id.desc())
        .limit(BARRA_MAX)
    )
    if filtro != "todas":
        stmt = stmt.where(Conversa.status == StatusConversa(filtro))
    return [{"conversa": c, "cliente": cli} for c, cli in session.execute(stmt)]


def contexto(session: Session, request: Request, **extra) -> dict:
    """Dados comuns a todas as telas: nome do negócio e barra lateral (com o filtro do cookie)."""
    filtro = filtro_da_requisicao(request)
    return {
        "negocio": configuracao.obter(session).negocio_nome,
        "barra": barra_lateral(session, filtro),
        "filtro_barra": filtro,
        "contagens": _contagens(session),
        "avisos_config": prontidao.avisos(session),
        "aprendizados_pendentes": session.scalar(
            select(func.count()).select_from(Aprendizado).where(
                Aprendizado.status == aprendizado.PENDENTE
            )
        ),
        **extra,
    }


def _contagens(session: Session) -> dict[str, int]:
    linhas = session.execute(select(Conversa.status, func.count()).group_by(Conversa.status))
    contagem = {s.value: 0 for s in StatusConversa}
    contagem.update({st.value: n for st, n in linhas})
    contagem["todas"] = sum(contagem.values())
    return contagem


@router.get("", response_class=HTMLResponse)
def lista(
    request: Request,
    session: SessionDep,
    filtro_q: Annotated[str | None, Query(alias="status")] = None,
):
    """Sem lista própria: abre a conversa do topo da barra lateral (ou mostra o estado vazio)."""
    filtro = filtro_da_requisicao(request, filtro_q)
    topo = barra_lateral(session, filtro)[:1]
    if topo:
        return RedirectResponse(
            f"/painel/conversas/{topo[0]['conversa'].id}", status.HTTP_303_SEE_OTHER
        )
    return templates.TemplateResponse(
        request, "lista.html", contexto(session, request, filtro=filtro)
    )


def _conversa_ou_404(session: Session, conversa_id: int) -> Conversa:
    conversa = session.get(Conversa, conversa_id)
    if conversa is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversa não encontrada")
    return conversa


@router.get("/conversas/{conversa_id}", response_class=HTMLResponse)
def detalhe(
    request: Request, conversa_id: int, session: SessionDep, msg: str | None = None
) -> HTMLResponse:
    conversa = _conversa_ou_404(session, conversa_id)
    aviso = None
    if msg == "aprendizados":  # texto fixo; só o número vem do banco, nunca da URL
        n = session.scalar(
            select(func.count()).select_from(Aprendizado).where(
                Aprendizado.conversa_id == conversa_id,
                Aprendizado.status == aprendizado.PENDENTE,
            )
        )
        if n:
            aviso = f"{n} aprendizado(s) para revisar em Configurações > Aprendizados"
    mensagens = session.scalars(
        select(Mensagem).where(Mensagem.conversa_id == conversa_id).order_by(Mensagem.id)
    ).all()
    return templates.TemplateResponse(
        request,
        "conversa.html",
        contexto(
            session,
            request,
            conversa=conversa,
            cliente=session.get(Cliente, conversa.cliente_id),
            mensagens=mensagens,
            ativa_id=conversa_id,
            aviso=aviso,
            motivo_transferencia=handoff.rotulo_motivo(conversa.transferida_motivo),
        ),
    )


@router.post("/conversas/{conversa_id}/devolver-bot")
def devolver_bot(
    conversa_id: int, session: SessionDep, llm: Annotated[LLM, Depends(get_llm)]
) -> RedirectResponse:
    conversa = _conversa_ou_404(session, conversa_id)
    criados = 0
    if conversa.status == StatusConversa.humano:
        try:  # aprender com o atendimento nunca impede de devolver a conversa
            criados = aprendizado.gerar_ao_devolver(session, llm, conversa)
        except Exception:
            session.rollback()
            logger.warning("Falha ao gerar aprendizados da conversa %s", conversa_id)
            criados = 0
        conversa = _conversa_ou_404(session, conversa_id)
        handoff.devolver_bot(conversa)
        session.commit()
    destino = f"/painel/conversas/{conversa_id}" + ("?msg=aprendizados" if criados else "")
    # 303: o navegador volta para a conversa com GET (padrão Post/Redirect/Get)
    return RedirectResponse(destino, status.HTTP_303_SEE_OTHER)


ERRO_JANELA_24H = (
    "Passaram mais de 24 h desde a última mensagem do cliente; "
    "o WhatsApp só permite responder dentro desse prazo."
)
CODIGO_FORA_DA_JANELA = 131047
HttpDep = Annotated[httpx.Client | None, Depends(get_whatsapp_http)]
TEXTO_MAX = 4096


async def _formulario(request: Request) -> dict[str, str]:
    """Lê application/x-www-form-urlencoded sem depender do python-multipart."""
    corpo = (await request.body()).decode("utf-8", "replace")
    return {k: v[-1] for k, v in parse_qs(corpo, keep_blank_values=True).items()}


Formulario = Annotated[dict[str, str], Depends(_formulario)]


@router.post("/conversas/{conversa_id}/mensagens")
def enviar_mensagem(
    conversa_id: int,
    session: SessionDep,
    http: HttpDep,
    form: Formulario,
) -> JSONResponse:
    """Atendente responde pelo painel: assume a conversa, envia pela Meta e grava."""
    conversa = _conversa_ou_404(session, conversa_id)
    texto = form.get("texto", "").strip()
    if not 1 <= len(texto) <= TEXTO_MAX:
        raise HTTPException(422, "Texto de 1 a 4096 caracteres")
    cliente = session.get(Cliente, conversa.cliente_id)
    if conversa.status == StatusConversa.bot:
        # o bot não responde por cima do atendente
        handoff.transferir(conversa, handoff.MotivoTransferencia.atendente_assumiu)
        session.commit()
    # Se a Meta recusar o envio abaixo, a conversa fica em `humano` de propósito: o atendente
    # assumiu, o erro aparece na tela e "Devolver para o bot" continua disponível.
    try:
        whatsapp = criar_whatsapp(configuracao.obter(session), http)
        wamid = whatsapp.enviar_texto(cliente.telefone, texto)
    except WhatsAppError as e:
        erro = ERRO_JANELA_24H if e.codigo == CODIGO_FORA_DA_JANELA else e.mensagem
        return JSONResponse({"ok": False, "erro": erro})
    mensagem = Mensagem(
        conversa_id=conversa.id,
        direcao=Direcao.saida,
        origem=Origem.humano,
        texto=texto,
        wa_message_id=wamid,
    )
    session.add(mensagem)
    conversa.atualizada_em = func.now()
    session.commit()
    return JSONResponse({"ok": True, "id": mensagem.id})


@router.get("/conversas/{conversa_id}/novas")
def novas_mensagens(
    request: Request, conversa_id: int, session: SessionDep, depois: int = 0
) -> JSONResponse:
    """Mensagens com id maior que `depois` (HTML pronto) e o status atual da conversa."""
    conversa = _conversa_ou_404(session, conversa_id)
    mensagens = session.scalars(
        select(Mensagem)
        .where(Mensagem.conversa_id == conversa_id, Mensagem.id > depois)
        .order_by(Mensagem.id)
    ).all()
    html = templates.get_template("_mensagens.html").render(mensagens=mensagens)
    return JSONResponse({"status": conversa.status.value, "html": html})


@router.get("/barra", response_class=HTMLResponse)
def barra(
    request: Request,
    session: SessionDep,
    ativa: str = "",
    filtro_q: Annotated[str | None, Query(alias="status")] = None,
) -> HTMLResponse:
    """Chips + lista lateral de conversas (atualizada por polling e ao trocar o filtro)."""
    ativa_id = int(ativa) if re.fullmatch(r"[0-9]{1,18}", ativa) else None
    filtro = filtro_da_requisicao(request, filtro_q)
    return templates.TemplateResponse(
        request,
        "_barra_lista.html",
        {
            "barra": barra_lateral(session, filtro),
            "ativa_id": ativa_id,
            "filtro_barra": filtro,
            "contagens": _contagens(session),
        },
    )
