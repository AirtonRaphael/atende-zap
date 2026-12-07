"""Login: criação de usuários e autenticação por e-mail/senha."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.senha import hash_senha, verificar_senha
from app.models.usuario import RoleUsuario, Usuario


def criar(
    session: Session, email: str, senha: str, role: RoleUsuario, tenant_id: int | None = None
) -> Usuario:
    usuario = Usuario(
        tenant_id=tenant_id, email=email, senha_hash=hash_senha(senha), role=role
    )
    session.add(usuario)
    session.flush()
    return usuario


def obter_por_email(session: Session, email: str) -> Usuario | None:
    return session.scalar(select(Usuario).where(Usuario.email == email))


def autenticar(session: Session, email: str, senha: str) -> Usuario | None:
    usuario = obter_por_email(session, email)
    if usuario is None or not usuario.ativo:
        return None
    if not verificar_senha(senha, usuario.senha_hash):
        return None
    return usuario
