"""Configurações do painel, em abas: Negócio, Dados do negócio, Informações, Aprendizados,
WhatsApp e IA."""
import re
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.api.deps import (
    criar_whatsapp,
    exigir_tenant_ativo,
    get_llm,
    get_llm_organizador,
    get_whatsapp_http,
)
from app.api.painel import (
    Formulario,
    SessionDep,
    contexto,
    proteger_csrf,
    templates,
)
from app.core.config import settings
from app.core.cripto import ChaveAusente
from app.integrations.whatsapp import WhatsAppError
from app.llm import LLM, IaNaoConfiguradaError, LLMError, Provedor
from app.models.tenant import Tenant
from app.services import (
    aprendizado,
    configuracao,
    conhecimento,
    consumo_llm,
    fatos,
    horario,
    organizador,
    servicos,
)
from app.services.conhecimento import PUBLICADO, RASCUNHO, TEXTO_MAX, SemRascunho
from app.services.organizador import OrganizacaoInvalida

router = APIRouter(
    prefix="/painel/configuracoes",
    tags=["painel"],
    dependencies=[Depends(proteger_csrf)],
)
TenantDep = Annotated[Tenant, Depends(exigir_tenant_ativo)]

ABAS = (
    ("negocio", "Negócio"),
    ("dados", "Dados do negócio"),
    ("informacoes", "Informações"),
    ("aprendizados", "Aprendizados"),
    ("whatsapp", "WhatsApp"),
    ("ia", "IA"),
)
_NOMES_ABAS = {chave for chave, _ in ABAS}
_AVISOS = {
    "salvo": "Configurações salvas.",
    "ativado": "Recebimento ativado.",
    "publicado": "Árvore publicada: o atendente virtual já usa estas informações.",
    "aprovado": "Aprendizado aprovado: o atendente virtual já pode usá-lo.",
    "descartado": "Aprendizado descartado.",
    "horario_salvo": "Horário de funcionamento salvo. O bot e a agenda já usam o novo horário.",
    "fatos_salvos": "Dados salvos. O bot já usa estes dados.",
    "servicos_salvos": "Serviços salvos. O bot e a agenda já usam esta lista.",
    "no_salvo": "Tópico salvo no rascunho. Publique para o atendente virtual usar.",
}
# campos de cada aba (o POST grava só os da própria aba)
_CAMPOS = {
    "negocio": ("negocio_nome", "atendente_telefone"),
    "whatsapp": (
        "whatsapp_phone_number_id", "whatsapp_waba_id", "whatsapp_token", "whatsapp_app_secret"
    ),
    "ia": ("llm_provedor", "llm_modelo", "llm_chave"),
}
_SEGREDOS = ("whatsapp_token", "whatsapp_app_secret", "llm_chave")
_PROVEDORES = (
    (Provedor.openai, "OpenAI"),
    (Provedor.anthropic, "Anthropic (Claude)"),
    (Provedor.gemini, "Google Gemini"),
    (Provedor.groq, "Groq"),
)
_MODELO_VALIDO = re.compile(r"[A-Za-z0-9._:/-]+")
_SO_DIGITOS = re.compile(r"\d*")


def _segredo_ilegivel(cfg) -> bool:
    for cifrado in (
        cfg.whatsapp_token_cifrado, cfg.whatsapp_app_secret_cifrado, cfg.llm_chave_cifrada
    ):
        if cifrado and configuracao.mascarar(cifrado) == "ilegível":
            return True
    return False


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


def _erro_ia(e: LLMError) -> str:
    """Português para o assinante; nunca repassa o texto do provedor (pode ter a chave)."""
    if isinstance(e, IaNaoConfiguradaError):
        return "IA não configurada: escolha o provedor, informe modelo e chave e salve."
    texto = str(e)
    achou = re.search(r"HTTP (\d{3})", texto)
    codigo = int(achou.group(1)) if achou else None
    if codigo in (401, 403):
        return "Chave de API inválida."
    if codigo == 400 and re.search(r"HTTP 400 chave\b", texto):
        return "Chave de API inválida."  # Gemini: 400 com API_KEY_INVALID
    if codigo == 404:
        return "Modelo não encontrado."
    if codigo == 429:
        return "Limite ou créditos do provedor esgotados."
    if codigo:
        return f"Erro do provedor ({codigo})."
    if "timeout" in texto:
        return "Erro do provedor (tempo esgotado)."
    return "Erro do provedor (sem resposta válida)."


def _linhas_horario(session: Session, tenant_id: int, form: dict[str, str]) -> list[dict]:
    """Uma linha por dia para o formulário: o que o dono digitou (se houve erro) ou o salvo."""
    atual = horario.obter(session, tenant_id)
    if any(c.startswith(("abre_", "fecha_")) for c in form):  # reexibe a tentativa rejeitada
        linhas = [
            {
                "nome": horario.NOMES_DIAS[d].capitalize(), "i": d,
                "aberto": f"aberto_{d}" in form,
                "abre": form.get(f"abre_{d}", ""), "fecha": form.get(f"fecha_{d}", ""),
            }
            for d in range(7)
        ]
        return linhas
    linhas = []
    for d in range(7):
        janela = atual.dias.get(d)
        linhas.append(
            {
                "nome": horario.NOMES_DIAS[d].capitalize(), "i": d, "aberto": janela is not None,
                "abre": janela[0].strftime("%H:%M") if janela else "09:00",
                "fecha": janela[1].strftime("%H:%M") if janela else "18:00",
            }
        )
    return linhas


LINHAS_NOVAS = 3  # linhas vazias para cadastrar serviços novos
_LINHAS_MAX = servicos.MAXIMO + LINHAS_NOVAS


def _campos_fatos(session: Session, tenant_id: int, form: dict[str, str]) -> list[dict]:
    """Campos do formulário de dados: o que o dono digitou (se houve erro) ou o salvo."""
    salvos = fatos.obter(session, tenant_id)
    return [
        {
            "chave": c.chave, "rotulo": c.rotulo, "ajuda": c.ajuda, "multilinha": c.multilinha,
            "maximo": c.maximo, "secao": c.secao,
            "valor": form.get(f"fato_{c.chave}", salvos[c.chave]),
        }
        for c in fatos.CAMPOS
    ]


def _linhas_servicos(session: Session, tenant_id: int, form: dict[str, str]) -> list[dict]:
    """Linhas da tabela de serviços: a tentativa rejeitada (se houve) ou o catálogo + vazias."""
    if "s_nome_0" in form:
        total = next((i for i in range(_LINHAS_MAX) if f"s_nome_{i}" not in form), _LINHAS_MAX)
        return [
            {
                "i": i, "nome": form[f"s_nome_{i}"], "preco": form.get(f"s_preco_{i}", ""),
                "duracao": form.get(f"s_duracao_{i}", ""), "desc": form.get(f"s_desc_{i}", ""),
                "ativo": f"s_ativo_{i}" in form,
            }
            for i in range(total)
        ]
    linhas = [
        {
            "nome": s.nome, "duracao": str(s.duracao_min), "desc": s.descricao, "ativo": s.ativo,
            "preco": "" if s.preco is None else f"{s.preco:.2f}".replace(".", ","),
        }
        for s in servicos.listar(session, tenant_id, so_ativos=False)
    ]
    linhas += [
        {"nome": "", "preco": "", "duracao": "60", "desc": "", "ativo": True}
        for _ in range(LINHAS_NOVAS)
    ]
    return [{"i": i, **linha} for i, linha in enumerate(linhas)]


def _pagina(
    request: Request,
    session: Session,
    tenant_id: int,
    aba: str,
    *,
    ok: str | None = None,
    erro: str | None = None,
    status_code: int = 200,
    form: dict[str, str] | None = None,
    **extra,
) -> HTMLResponse:
    cfg = configuracao.obter(session, tenant_id)
    base = settings.n8n_webhook_url
    if erro is None and _segredo_ilegivel(cfg):
        erro = "Token/segredo ilegível: a CONFIG_CHAVE mudou ou está vazia. Cole-os de novo."
    dados = contexto(
        session,
        tenant_id,
        request,
        aba=aba,
        abas=ABAS,
        cfg=cfg,
        ok=ok,
        erro=erro,
        sem_api_token=not settings.api_token,
        form=form or {},
        **extra,
    )
    if aba == "whatsapp":
        dados["webhook_url"] = base + ("" if base.endswith("/") else "/") + "webhook/whatsapp"
        dados["mascara_token"] = configuracao.mascarar(cfg.whatsapp_token_cifrado)
        dados["mascara_secret"] = configuracao.mascarar(cfg.whatsapp_app_secret_cifrado)
    elif aba == "ia":
        dados["mascara_llm"] = configuracao.mascarar(cfg.llm_chave_cifrada)
        dados["consumo"] = consumo_llm.do_mes(session)
        dados["provedores"] = _PROVEDORES
    elif aba == "aprendizados":
        dados["pendentes"] = aprendizado.pendentes(session, tenant_id)
        dados.setdefault("editados", {})
    elif aba == "dados":
        dados["fatos_campos"] = _campos_fatos(session, tenant_id, form or {})
        dados["servicos_linhas"] = _linhas_servicos(session, tenant_id, form or {})
        dados["horario_linhas"] = _linhas_horario(session, tenant_id, form or {})
        dados["duracao_min"], dados["duracao_max"] = servicos.DURACAO_MIN, servicos.DURACAO_MAX
    elif aba == "informacoes":
        rascunho = conhecimento.ler(session, tenant_id, RASCUNHO)
        dados["rascunho"] = rascunho
        dados["publicada"] = conhecimento.ler(session, tenant_id, PUBLICADO)
        dados["texto_max"] = TEXTO_MAX
        dados.setdefault("lacunas", [])
        if "numeros_ausentes" not in dados:
            dados["numeros_ausentes"] = (
                organizador.numeros_ausentes(cfg.informacoes_texto, rascunho) if rascunho else []
            )
    return templates.TemplateResponse(
        request, f"config/{aba}.html", dados, status_code=status_code
    )


def _aba_ou_404(aba: str) -> str:
    if aba not in _NOMES_ABAS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aba não encontrada")
    return aba


@router.get("")
def inicio() -> RedirectResponse:
    return RedirectResponse("/painel/configuracoes/negocio", status.HTTP_303_SEE_OTHER)


# Rotas fixas antes de "/{aba}": "testar" etc. não são abas.
HttpDep = Annotated[httpx.Client | None, Depends(get_whatsapp_http)]


@router.post("/testar", response_class=HTMLResponse)
def testar_conexao(
    request: Request, session: SessionDep, tenant: TenantDep, http: HttpDep
) -> HTMLResponse:
    try:
        info = criar_whatsapp(configuracao.obter(session, tenant.id), http).consultar_numero()
    except WhatsAppError as e:
        return _pagina(request, session, tenant.id, "whatsapp", erro=e.mensagem)
    return _pagina(
        request, session, tenant.id, "whatsapp",
        ok=f"Conectado: {info['nome']} ({info['numero']})",
    )


@router.post("/ativar", response_class=HTMLResponse)
def ativar_recebimento(
    request: Request, session: SessionDep, tenant: TenantDep, http: HttpDep
) -> HTMLResponse:
    cfg = configuracao.obter(session, tenant.id)
    if not cfg.whatsapp_waba_id:
        return _pagina(
            request, session, tenant.id, "whatsapp", erro="Informe o ID da conta (WABA) e salve."
        )
    try:
        criar_whatsapp(cfg, http).inscrever_app(cfg.whatsapp_waba_id)
    except WhatsAppError as e:
        return _pagina(request, session, tenant.id, "whatsapp", erro=e.mensagem)
    return _pagina(request, session, tenant.id, "whatsapp", ok=_AVISOS["ativado"])


@router.post("/testar-ia", response_class=HTMLResponse)
def testar_ia(
    request: Request, session: SessionDep, tenant: TenantDep,
    llm: Annotated[LLM, Depends(get_llm)],
) -> HTMLResponse:
    try:
        llm.responder([{"role": "user", "content": "Responda apenas: ok"}])
    except LLMError as e:
        return _pagina(request, session, tenant.id, "ia", erro=_erro_ia(e))
    modelo = configuracao.obter(session, tenant.id).llm_modelo
    return _pagina(request, session, tenant.id, "ia", ok=f"IA respondendo (modelo {modelo})")


# ---- Informações do negócio ----


def _salvar_texto(session: Session, tenant_id: int, form: dict[str, str]) -> str | None:
    """Grava o texto livre se veio no formulário. Devolve a mensagem de erro, se houver."""
    texto = form.get("informacoes_texto")
    if texto is None:
        return None
    texto = texto.replace("\r\n", "\n")
    if len(texto) > TEXTO_MAX:
        return f"O texto passa de {TEXTO_MAX} caracteres. Reduza e tente de novo."
    configuracao.obter(session, tenant_id).informacoes_texto = texto
    return None  # quem chama confirma a transação


@router.post("/informacoes", response_model=None)
def salvar_informacoes(
    request: Request, session: SessionDep, tenant: TenantDep, form: Formulario
) -> HTMLResponse | RedirectResponse:
    if (erro := _salvar_texto(session, tenant.id, form)) is not None:
        return _pagina(request, session, tenant.id, "informacoes", erro=erro, form=form)
    session.commit()
    return RedirectResponse(
        "/painel/configuracoes/informacoes?msg=salvo", status.HTTP_303_SEE_OTHER
    )


# ---- Dados do negócio (formulário: fonte autoritativa do bot) ----


@router.post("/dados/horario", response_model=None)
def salvar_horario(
    request: Request, session: SessionDep, tenant: TenantDep, form: Formulario
) -> HTMLResponse | RedirectResponse:
    dias = {
        d: (form.get(f"abre_{d}", ""), form.get(f"fecha_{d}", "")) if f"aberto_{d}" in form
        else None
        for d in range(7)
    }
    try:
        horario.salvar(session, tenant.id, dias)
    except horario.HorarioInvalidoConfig as e:  # mensagens fixas do serviço
        erro = str(e)
    else:
        session.commit()
        return RedirectResponse(
            "/painel/configuracoes/dados?msg=horario_salvo", status.HTTP_303_SEE_OTHER
        )
    return _pagina(request, session, tenant.id, "dados", erro=erro, status_code=422, form=form)


@router.post("/dados/fatos", response_model=None)
def salvar_fatos(
    request: Request, session: SessionDep, tenant: TenantDep, form: Formulario
) -> HTMLResponse | RedirectResponse:
    try:
        fatos.salvar(
            session, tenant.id, {c.chave: form.get(f"fato_{c.chave}", "") for c in fatos.CAMPOS}
        )
    except fatos.FatosInvalidos as e:  # mensagens fixas do serviço
        return _pagina(request, session, tenant.id, "dados", erro=str(e), status_code=422, form=form)
    session.commit()
    return RedirectResponse(
        "/painel/configuracoes/dados?msg=fatos_salvos", status.HTTP_303_SEE_OTHER
    )


@router.post("/dados/servicos", response_model=None)
def salvar_servicos(
    request: Request, session: SessionDep, tenant: TenantDep, form: Formulario
) -> HTMLResponse | RedirectResponse:
    itens = [
        {
            "nome": form[f"s_nome_{i}"], "preco": form.get(f"s_preco_{i}", ""),
            "duracao_min": form.get(f"s_duracao_{i}", ""), "descricao": form.get(f"s_desc_{i}", ""),
            "ativo": f"s_ativo_{i}" in form, "linha": i + 1,
        }
        for i in range(_LINHAS_MAX)
        if form.get(f"s_nome_{i}", "").strip()  # sem nome: linha vazia ou serviço removido
    ]
    try:
        servicos.salvar_lista(session, tenant.id, itens)
    except servicos.ServicosInvalidos as e:  # mensagens fixas do serviço
        return _pagina(request, session, tenant.id, "dados", erro=str(e), status_code=422, form=form)
    session.commit()
    return RedirectResponse(
        "/painel/configuracoes/dados?msg=servicos_salvos", status.HTTP_303_SEE_OTHER
    )


@router.post("/informacoes/organizar", response_class=HTMLResponse)
def organizar_informacoes(
    request: Request,
    session: SessionDep,
    tenant: TenantDep,
    form: Formulario,
    llm: Annotated[LLM, Depends(get_llm_organizador)],
) -> HTMLResponse:
    if (erro := _salvar_texto(session, tenant.id, form)) is not None:
        return _pagina(request, session, tenant.id, "informacoes", erro=erro, form=form)
    session.commit()  # grava o texto já aqui: o pedido de confirmação abaixo pode interromper
    cfg = configuracao.obter(session, tenant.id)
    if cfg.arvore_editada and form.get("confirmar") != "1":
        return _pagina(request, session, tenant.id, "informacoes", confirmar=True)
    try:
        resultado = organizador.organizar_e_gravar(session, tenant.id, llm)
    except OrganizacaoInvalida as e:
        return _pagina(request, session, tenant.id, "informacoes", erro=str(e))
    except LLMError as e:
        return _pagina(
            request, session, tenant.id, "informacoes",
            erro="Não foi possível organizar. " + _erro_ia(e),
        )
    session.commit()  # rascunho organizado
    return _pagina(
        request,
        session,
        tenant.id,
        "informacoes",
        ok="Rascunho gerado. Confira e clique em Publicar.",
        lacunas=resultado.lacunas,
        numeros_ausentes=resultado.numeros_ausentes,
    )


@router.post("/informacoes/nos/{no_id}", response_model=None)
def editar_no(
    request: Request, no_id: int, session: SessionDep, tenant: TenantDep, form: Formulario
) -> HTMLResponse | RedirectResponse:
    try:
        conhecimento.editar_no(
            session, tenant.id, no_id, form.get("titulo", ""),
            form.get("conteudo", "").replace("\r\n", "\n"),
        )
    except ValueError as e:
        return _pagina(request, session, tenant.id, "informacoes", erro=str(e))
    session.commit()
    return RedirectResponse(
        "/painel/configuracoes/informacoes?msg=no_salvo", status.HTTP_303_SEE_OTHER
    )


@router.post("/informacoes/publicar", response_model=None)
def publicar(
    request: Request, session: SessionDep, tenant: TenantDep
) -> HTMLResponse | RedirectResponse:
    try:
        conhecimento.publicar(session, tenant.id)
    except SemRascunho as e:
        return _pagina(request, session, tenant.id, "informacoes", erro=str(e))
    session.commit()
    return RedirectResponse(
        "/painel/configuracoes/informacoes?msg=publicado", status.HTTP_303_SEE_OTHER
    )


# ---- Aprendizados ----

router_aprendizados = APIRouter(
    prefix="/painel/aprendizados",
    tags=["painel"],
    dependencies=[Depends(proteger_csrf)],
)
_VOLTAR = "/painel/configuracoes/aprendizados"


@router_aprendizados.post("/{aprendizado_id}/aprovar", response_model=None)
def aprovar_aprendizado(
    request: Request, aprendizado_id: int, session: SessionDep, tenant: TenantDep,
    form: Formulario,
) -> HTMLResponse | RedirectResponse:
    try:
        aprendizado.aprovar(
            session, tenant.id, aprendizado_id, form.get("pergunta", ""),
            form.get("resposta", "").replace("\r\n", "\n"), form.get("caminho", ""),
        )
    except ValueError as e:
        editados = {  # devolve o que o dono digitou: o erro não pode descartar a edição
            aprendizado_id: {c: form.get(c, "") for c in ("pergunta", "resposta", "caminho")}
        }
        return _pagina(
            request, session, tenant.id, "aprendizados", erro=str(e), status_code=422,
            editados=editados,
        )
    session.commit()
    return RedirectResponse(f"{_VOLTAR}?msg=aprovado", status.HTTP_303_SEE_OTHER)


@router_aprendizados.post("/{aprendizado_id}/descartar", response_model=None)
def descartar_aprendizado(
    request: Request, aprendizado_id: int, session: SessionDep, tenant: TenantDep
) -> HTMLResponse | RedirectResponse:
    try:
        aprendizado.descartar(session, tenant.id, aprendizado_id)
    except ValueError as e:
        return _pagina(request, session, tenant.id, "aprendizados", erro=str(e), status_code=422)
    session.commit()
    return RedirectResponse(f"{_VOLTAR}?msg=descartado", status.HTTP_303_SEE_OTHER)


# ---- Abas ----


@router.get("/{aba}", response_class=HTMLResponse)
def ver_aba(
    request: Request, aba: str, session: SessionDep, tenant: TenantDep, msg: str | None = None
) -> HTMLResponse:
    # só textos fixos: o valor de ?msg= nunca vai para o HTML
    return _pagina(request, session, tenant.id, _aba_ou_404(aba), ok=_AVISOS.get(msg or ""))


@router.post("/{aba}", response_model=None)
def salvar_aba(
    request: Request, aba: str, session: SessionDep, tenant: TenantDep, form: Formulario
) -> HTMLResponse | RedirectResponse:
    if _aba_ou_404(aba) not in _CAMPOS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aba não encontrada")
    campos = _CAMPOS[aba]
    valores = {c: form[c] for c in campos if c in form and c not in _SEGREDOS}
    if (erro := _validar({c: form[c] for c in campos if c in form})) is not None:
        return _pagina(request, session, tenant.id, aba, erro=erro, form=valores)
    try:
        configuracao.atualizar(
            session, tenant.id, configuracao.Alteracao(**{c: form.get(c) for c in campos})
        )
    except configuracao.ChaveDoNovoProvedor as e:
        return _pagina(request, session, tenant.id, aba, erro=str(e), form=valores)
    except ChaveAusente:
        return _pagina(
            request, session, tenant.id, aba, erro="Defina CONFIG_CHAVE no .env e reinicie a API."
        )
    session.commit()
    return RedirectResponse(f"/painel/configuracoes/{aba}?msg=salvo", status.HTTP_303_SEE_OTHER)
