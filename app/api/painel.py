"""Painel web do atendente: lista de conversas, histórico e devolver para o bot."""
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import criar_whatsapp, get_llm, get_whatsapp_http
from app.core.config import settings
from app.core.cripto import ChaveAusente
from app.db.session import get_session
from app.integrations.whatsapp import WhatsAppError
from app.llm import LLM, IaNaoConfiguradaError, LLMError, Provedor
from app.models import Cliente, Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.services import configuracao, handoff

templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")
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


def _contagens(session: Session) -> dict[str, int]:
    linhas = session.execute(select(Conversa.status, func.count()).group_by(Conversa.status))
    contagem = {s.value: 0 for s in StatusConversa}
    contagem.update({st.value: n for st, n in linhas})
    contagem["todas"] = sum(contagem.values())
    return contagem


@router.get("", response_class=HTMLResponse)
def lista(
    request: Request, session: SessionDep, status: StatusConversa | None = None
) -> HTMLResponse:
    ultima = (
        select(Mensagem.conversa_id, func.max(Mensagem.id).label("msg_id"))
        .group_by(Mensagem.conversa_id)
        .subquery()
    )
    stmt = (
        select(Conversa, Cliente, Mensagem)
        .join(Cliente, Cliente.id == Conversa.cliente_id)
        .outerjoin(ultima, ultima.c.conversa_id == Conversa.id)
        .outerjoin(Mensagem, Mensagem.id == ultima.c.msg_id)
        .order_by(Conversa.atualizada_em.desc(), Conversa.id.desc())
    )
    if status is not None:
        stmt = stmt.where(Conversa.status == status)
    conversas = [
        {"conversa": c, "cliente": cli, "ultima": m} for c, cli, m in session.execute(stmt)
    ]
    return templates.TemplateResponse(
        request,
        "lista.html",
        {
            "conversas": conversas,
            "filtro": status.value if status else "todas",
            "contagens": _contagens(session),
            "negocio": configuracao.obter(session).negocio_nome,
        },
    )


def _conversa_ou_404(session: Session, conversa_id: int) -> Conversa:
    conversa = session.get(Conversa, conversa_id)
    if conversa is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversa não encontrada")
    return conversa


@router.get("/conversas/{conversa_id}", response_class=HTMLResponse)
def detalhe(request: Request, conversa_id: int, session: SessionDep) -> HTMLResponse:
    conversa = _conversa_ou_404(session, conversa_id)
    mensagens = session.scalars(
        select(Mensagem).where(Mensagem.conversa_id == conversa_id).order_by(Mensagem.id)
    ).all()
    return templates.TemplateResponse(
        request,
        "conversa.html",
        {
            "conversa": conversa,
            "cliente": session.get(Cliente, conversa.cliente_id),
            "mensagens": mensagens,
            "negocio": configuracao.obter(session).negocio_nome,
        },
    )


@router.post("/conversas/{conversa_id}/devolver-bot")
def devolver_bot(conversa_id: int, session: SessionDep) -> RedirectResponse:
    conversa = _conversa_ou_404(session, conversa_id)
    if conversa.status == StatusConversa.humano:
        handoff.devolver_bot(conversa)
        session.commit()
    # 303: o navegador volta para a conversa com GET (padrão Post/Redirect/Get)
    return RedirectResponse(f"/painel/conversas/{conversa_id}", status.HTTP_303_SEE_OTHER)


# ---- Configurações (WhatsApp e dados do negócio) ----

_AVISOS = {"salvo": "Configurações salvas.", "ativado": "Recebimento ativado."}
_CAMPOS = (
    "negocio_nome",
    "atendente_telefone",
    "whatsapp_phone_number_id",
    "whatsapp_waba_id",
    "whatsapp_token",
    "whatsapp_app_secret",
    "llm_provedor",
    "llm_modelo",
    "llm_chave",
)
_SEGREDOS = ("whatsapp_token", "whatsapp_app_secret", "llm_chave")
_PROVEDORES = (
    (Provedor.openai, "OpenAI"),
    (Provedor.anthropic, "Anthropic (Claude)"),
    (Provedor.gemini, "Google Gemini"),
    (Provedor.groq, "Groq"),
)
_MODELO_VALIDO = re.compile(r"[A-Za-z0-9._:/-]+")


async def _formulario(request: Request) -> dict[str, str]:
    """Lê application/x-www-form-urlencoded sem depender do python-multipart."""
    corpo = (await request.body()).decode("utf-8", "replace")
    return {k: v[-1] for k, v in parse_qs(corpo, keep_blank_values=True).items()}


def _segredo_ilegivel(cfg) -> bool:
    for cifrado in (
        cfg.whatsapp_token_cifrado, cfg.whatsapp_app_secret_cifrado, cfg.llm_chave_cifrada
    ):
        if cifrado and configuracao.mascarar(cifrado) == "ilegível":
            return True
    return False


_SO_DIGITOS = re.compile(r"\d*")


def _validar(form: dict[str, str]) -> str | None:
    """Erro em português para o primeiro campo inválido; None se tudo certo."""

    def campo(nome: str) -> str | None:
        valor = form.get(nome)
        return None if valor is None else valor.strip()

    nome = campo("negocio_nome")
    if nome is not None and not (1 <= len(nome) <= 120):
        return "O nome do negócio é obrigatório e deve ter até 120 caracteres."
    tel = campo("atendente_telefone")
    if tel and not (tel.isascii() and tel.isdigit() and 10 <= len(tel) <= 15):
        return "Telefone do atendente: use só números, com DDI e DDD (10 a 15 dígitos)."
    for chave, rotulo in (
        ("whatsapp_phone_number_id", "ID do número de telefone"),
        ("whatsapp_waba_id", "ID da conta (WABA)"),
    ):
        valor = campo(chave)
        if valor and not (_SO_DIGITOS.fullmatch(valor) and valor.isascii() and len(valor) <= 40):
            return f"{rotulo}: use só números (até 40 dígitos). Não cole o token aqui."
    provedor = campo("llm_provedor")
    if provedor and provedor not in {p.value for p in Provedor}:
        return "Provedor de IA inválido: escolha uma das opções da lista."
    modelo = campo("llm_modelo")
    if provedor and modelo is not None and not modelo:
        return "Informe o modelo de IA (ex.: claude-haiku-5-5)."
    if modelo and not (len(modelo) <= 80 and _MODELO_VALIDO.fullmatch(modelo)):
        return "Modelo de IA: até 80 caracteres, só letras, números e . _ : / -"
    return None


def _milhar(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _consumo_do_mes(session: Session) -> dict[str, str]:
    """Tokens das respostas do bot no mês corrente (UTC), já formatados."""
    inicio = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    entrada, saida, cache = session.execute(
        select(
            func.coalesce(func.sum(Mensagem.tokens_entrada), 0),
            func.coalesce(func.sum(Mensagem.tokens_saida), 0),
            func.coalesce(func.sum(Mensagem.tokens_cache), 0),
        ).where(Mensagem.criado_em >= inicio)
    ).one()
    return {"entrada": _milhar(entrada), "saida": _milhar(saida), "cache": _milhar(cache)}


def _pagina_config(
    request: Request,
    session: Session,
    *,
    ok: str | None = None,
    erro: str | None = None,
    status_code: int = 200,
    form: dict[str, str] | None = None,
) -> HTMLResponse:
    cfg = configuracao.obter(session)
    base = settings.n8n_webhook_url
    if erro is None and _segredo_ilegivel(cfg):
        erro = "Token/segredo ilegível: a CONFIG_CHAVE mudou ou está vazia. Cole-os de novo."
    return templates.TemplateResponse(
        request,
        "configuracoes.html",
        {
            "negocio": cfg.negocio_nome,
            "cfg": cfg,
            "mascara_token": configuracao.mascarar(cfg.whatsapp_token_cifrado),
            "mascara_secret": configuracao.mascarar(cfg.whatsapp_app_secret_cifrado),
            "mascara_llm": configuracao.mascarar(cfg.llm_chave_cifrada),
            "consumo": _consumo_do_mes(session),
            "provedores": _PROVEDORES,
            "webhook_url": base + ("" if base.endswith("/") else "/") + "webhook/whatsapp",
            "ok": ok,
            "erro": erro,
            "sem_api_token": not settings.api_token,
            "form": form or {},
        },
        status_code=status_code,
    )


@router.get("/configuracoes", response_class=HTMLResponse)
def configuracoes(request: Request, session: SessionDep, msg: str | None = None) -> HTMLResponse:
    # só textos fixos: o valor de ?msg= nunca vai para o HTML
    return _pagina_config(request, session, ok=_AVISOS.get(msg or ""))


@router.post("/configuracoes", response_model=None)
def salvar_configuracoes(
    request: Request,
    session: SessionDep,
    form: Annotated[dict[str, str], Depends(_formulario)],
) -> HTMLResponse | RedirectResponse:
    if (erro := _validar(form)) is not None:
        valores = {c: form[c] for c in _CAMPOS if c in form and c not in _SEGREDOS}
        return _pagina_config(request, session, erro=erro, form=valores)
    try:
        configuracao.atualizar(
            session, configuracao.Alteracao(**{c: form.get(c) for c in _CAMPOS})
        )
    except configuracao.ChaveDoNovoProvedor as e:
        valores = {c: form[c] for c in _CAMPOS if c in form and c not in _SEGREDOS}
        return _pagina_config(request, session, erro=str(e), form=valores)
    except ChaveAusente:
        return _pagina_config(
            request, session, erro="Defina CONFIG_CHAVE no .env e reinicie a API."
        )
    return RedirectResponse("/painel/configuracoes?msg=salvo", status.HTTP_303_SEE_OTHER)


HttpDep = Annotated[httpx.Client | None, Depends(get_whatsapp_http)]


@router.post("/configuracoes/testar", response_class=HTMLResponse)
def testar_conexao(request: Request, session: SessionDep, http: HttpDep) -> HTMLResponse:
    try:
        info = criar_whatsapp(configuracao.obter(session), http).consultar_numero()
    except WhatsAppError as e:
        return _pagina_config(request, session, erro=e.mensagem)
    return _pagina_config(request, session, ok=f"Conectado: {info['nome']} ({info['numero']})")


@router.post("/configuracoes/ativar", response_class=HTMLResponse)
def ativar_recebimento(request: Request, session: SessionDep, http: HttpDep) -> HTMLResponse:
    cfg = configuracao.obter(session)
    if not cfg.whatsapp_waba_id:
        return _pagina_config(request, session, erro="Informe o ID da conta (WABA) e salve.")
    try:
        criar_whatsapp(cfg, http).inscrever_app(cfg.whatsapp_waba_id)
    except WhatsAppError as e:
        return _pagina_config(request, session, erro=e.mensagem)
    return _pagina_config(request, session, ok=_AVISOS["ativado"])


def _erro_ia(e: LLMError) -> str:
    """Português para o assinante; nunca repassa o texto do provedor (pode ter a chave)."""
    if isinstance(e, IaNaoConfiguradaError):
        return "IA não configurada: escolha o provedor, informe modelo e chave e salve."
    texto = str(e)
    achou = re.search(r"HTTP (\d{3})", texto)
    codigo = int(achou.group(1)) if achou else None
    if codigo in (401, 403):
        return "Chave de API inválida."
    if codigo == 400 and texto.startswith(f"{Provedor.gemini.value}:"):
        return "Chave de API inválida."  # o Gemini responde 400 para chave inválida
    if codigo == 404:
        return "Modelo não encontrado."
    if codigo == 429:
        return "Limite ou créditos do provedor esgotados."
    if codigo:
        return f"Erro do provedor ({codigo})."
    if "timeout" in texto:
        return "Erro do provedor (tempo esgotado)."
    return "Erro do provedor (sem resposta válida)."


@router.post("/configuracoes/testar-ia", response_class=HTMLResponse)
def testar_ia(
    request: Request, session: SessionDep, llm: Annotated[LLM, Depends(get_llm)]
) -> HTMLResponse:
    try:
        llm.responder([{"role": "user", "content": "Responda apenas: ok"}])
    except LLMError as e:
        return _pagina_config(request, session, erro=_erro_ia(e))
    modelo = configuracao.obter(session).llm_modelo
    return _pagina_config(request, session, ok=f"IA respondendo (modelo {modelo})")
