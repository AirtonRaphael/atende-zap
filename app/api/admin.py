"""Painel do dono da plataforma: provisionar tenants e gerenciar status (licença/assinatura).

Fluxo pensado para "venda fechada, eu provisiono o cliente": o admin cria o tenant e o primeiro
usuário assinante numa única operação. Todo tenant novo nasce em `trial`; o admin promove para
`ativo` manualmente depois de confirmar o pagamento (é o mesmo botão de status usado para suspender)."""
from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import exigir_admin
from app.api.painel import Formulario, proteger_csrf, versao_estatica
from app.db.session import get_session
from app.models import Aprendizado, Conversa, Mensagem
from app.models.tenant import StatusTenant, Tenant
from app.models.usuario import RoleUsuario, Usuario
from app.services import aprendizado, tenants, usuarios

templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")
templates.env.globals["versao_estatica"] = versao_estatica
templates.env.globals["negocio"] = "Admin"

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(exigir_admin), Depends(proteger_csrf)],
)
SessionDep = Annotated[Session, Depends(get_session)]

STATUS_OPCOES = [s.value for s in StatusTenant]


UsuarioDep = Annotated[Usuario, Depends(exigir_admin)]


def _item_tenant(session: Session, t: Tenant) -> dict:
    n_usuarios = session.scalar(select(func.count(Usuario.id)).where(Usuario.tenant_id == t.id))
    expira = tenants.trial_expira_em(t)
    return {
        "tenant": t, "n_usuarios": n_usuarios, "trial_expira_em": expira,
        "trial_expirado": bool(expira and expira < date.today()),
    }


@router.get("", response_class=HTMLResponse)
def dashboard(request: Request, session: SessionDep, usuario: UsuarioDep):
    contagens = {s.value: 0 for s in StatusTenant}
    linhas = session.execute(
        select(Tenant.status, func.count(Tenant.id)).group_by(Tenant.status)
    ).all()
    for status_tenant, total in linhas:
        contagens[status_tenant.value] = total
    return templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        {"secao": "dashboard", "contagens": contagens, "usuario": {"email": usuario.email}},
    )


@router.get("/tenants", response_class=HTMLResponse)
def listar_tenants(
    request: Request, session: SessionDep, usuario: UsuarioDep, confirmacao: str | None = None
):
    todos = tenants.listar(session)
    itens = [_item_tenant(session, t) for t in todos]
    return templates.TemplateResponse(
        request,
        "admin/tenants.html",
        {
            "secao": "tenants", "tenants": itens, "erro": None, "form": None,
            "confirmacao": confirmacao, "usuario": {"email": usuario.email},
        },
    )


@router.post("/tenants")
def criar_tenant(request: Request, session: SessionDep, form: Formulario, usuario: UsuarioDep):
    nome = (form.get("nome") or "").strip()
    slug = (form.get("slug") or "").strip().lower()
    email = (form.get("email") or "").strip().lower()
    senha = form.get("senha") or ""

    erro = None
    if not email:
        erro = "Informe o e-mail do assinante."
    elif not senha or len(senha) < 8:
        erro = "A senha precisa ter ao menos 8 caracteres."
    elif usuarios.obter_por_email(session, email) is not None:
        erro = f"Já existe um usuário com o e-mail '{email}'."

    if erro is None:
        try:
            tenant = tenants.criar(session, nome=nome, slug=slug)
        except tenants.TenantInvalido as exc:
            erro = str(exc)

    if erro is not None:
        todos = tenants.listar(session)
        itens = [_item_tenant(session, t) for t in todos]
        return templates.TemplateResponse(
            request,
            "admin/tenants.html",
            {
                "secao": "tenants", "tenants": itens, "erro": erro,
                "form": {"nome": nome, "slug": slug, "email": email},
                "usuario": {"email": usuario.email},
            },
            status_code=200,
        )

    usuarios.criar(session, email, senha, RoleUsuario.assinante, tenant_id=tenant.id)
    session.commit()
    return RedirectResponse(f"/admin/tenants/{tenant.id}", status_code=303)


@router.get("/tenants/{tenant_id}", response_class=HTMLResponse)
def detalhe_tenant(
    request: Request, session: SessionDep, usuario: UsuarioDep, tenant_id: int,
    confirmacao: str | None = None,
):
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tenant não encontrado")
    usuarios_do_tenant = list(
        session.scalars(select(Usuario).where(Usuario.tenant_id == tenant_id))
    )
    atividade = {
        "n_conversas": session.scalar(
            select(func.count(Conversa.id)).where(Conversa.tenant_id == tenant_id)
        ),
        "n_mensagens": session.scalar(
            select(func.count(Mensagem.id)).where(Mensagem.tenant_id == tenant_id)
        ),
        "aprendizados_pendentes": aprendizado.contar_pendentes(session, tenant_id),
        "ultima_atividade": session.scalar(
            select(func.max(Conversa.atualizada_em)).where(Conversa.tenant_id == tenant_id)
        ),
    }
    trial_expira_em = tenants.trial_expira_em(tenant)
    return templates.TemplateResponse(
        request,
        "admin/tenant_detalhe.html",
        {
            "secao": "tenants", "tenant": tenant, "usuarios": usuarios_do_tenant,
            "status_opcoes": STATUS_OPCOES, "confirmacao": confirmacao,
            "trial_expira_em": trial_expira_em,
            "trial_expirado": bool(trial_expira_em and trial_expira_em < date.today()),
            "atividade": atividade,
            "usuario": {"email": usuario.email},
        },
    )


@router.post("/tenants/{tenant_id}/status")
def mudar_status_tenant(session: SessionDep, tenant_id: int, form: Formulario):
    valor = form.get("status") or ""
    try:
        novo_status = StatusTenant(valor)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Status inválido") from None
    try:
        tenants.mudar_status(session, tenant_id, novo_status)
    except tenants.TenantInvalido as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    session.commit()
    return RedirectResponse(
        f"/admin/tenants/{tenant_id}?confirmacao=Status atualizado para {novo_status.value}.",
        status_code=303,
    )


@router.post("/tenants/{tenant_id}/excluir")
def excluir_tenant(session: SessionDep, tenant_id: int, form: Formulario):
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tenant não encontrado")
    if (form.get("slug") or "").strip().lower() != tenant.slug:
        return RedirectResponse(
            f"/admin/tenants/{tenant_id}?confirmacao=Slug não confere: tenant não foi excluído.",
            status_code=303,
        )
    nome = tenant.nome
    tenants.excluir(session, tenant_id)
    session.commit()
    return RedirectResponse(
        f"/admin/tenants?confirmacao=Tenant '{nome}' excluído definitivamente.", status_code=303
    )
