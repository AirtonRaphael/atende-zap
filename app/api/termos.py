"""Termos de Uso: texto público + tela de aceite obrigatório (checkbox) para o assinante.

Todo `assinante` nasce sem `aceite_termos_em` (ver `app/services/usuarios.criar`). O gate fica em
`exigir_tenant_ativo` (app/api/deps.py): sem aceite, qualquer rota de /painel redireciona pra cá
(ver `app.main.termos_nao_aceitos`). Depois de aceitar, a data grava em `usuarios.aceite_termos_em`
e não se pede de novo.
"""
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.api.deps import get_usuario_atual
from app.api.painel import Formulario, proteger_csrf, versao_estatica
from app.db.session import get_session
from app.models.usuario import RoleUsuario, Usuario

router = APIRouter(tags=["termos"])
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")
templates.env.globals["versao_estatica"] = versao_estatica
SessionDep = Annotated[Session, Depends(get_session)]

VERSAO_TERMOS = "1.0 — dezembro/2026"


def _usuario_ou_none(session: Session, request: Request) -> Usuario | None:
    try:
        return get_usuario_atual(session, request.cookies.get("access_token"))
    except HTTPException:
        return None


def _next_seguro(valor: str | None) -> str:
    """Só aceita um caminho interno de /painel; qualquer outra coisa cai no padrão."""
    if valor and valor.startswith("/painel"):
        return valor
    return "/painel"


@router.get("/termos", response_class=HTMLResponse)
def tela_termos(request: Request, session: SessionDep, next: str | None = None):
    usuario = _usuario_ou_none(session, request)
    pode_aceitar = (
        usuario is not None
        and usuario.role == RoleUsuario.assinante
        and usuario.aceite_termos_em is None
    )
    return templates.TemplateResponse(
        request,
        "termos.html",
        {
            "versao_termos": VERSAO_TERMOS,
            "pode_aceitar": pode_aceitar,
            "ja_aceitou": bool(usuario and usuario.aceite_termos_em is not None),
            "next": _next_seguro(next),
            "erro": None,
        },
    )


@router.post("/termos", dependencies=[Depends(proteger_csrf)])
def aceitar_termos(
    request: Request,
    session: SessionDep,
    usuario: Annotated[Usuario, Depends(get_usuario_atual)],
    form: Formulario,
):
    if usuario.role != RoleUsuario.assinante:
        raise HTTPException(403, "Restrito ao assinante")

    destino = _next_seguro(form.get("next"))
    if (form.get("aceite") or "") != "on":
        return templates.TemplateResponse(
            request,
            "termos.html",
            {
                "versao_termos": VERSAO_TERMOS,
                "pode_aceitar": True,
                "ja_aceitou": False,
                "next": destino,
                "erro": "Marque a caixa confirmando que você leu e concorda com os Termos de Uso.",
            },
            status_code=400,
        )

    usuario.aceite_termos_em = datetime.now(timezone.utc)
    session.commit()
    return RedirectResponse(destino, status_code=303)
