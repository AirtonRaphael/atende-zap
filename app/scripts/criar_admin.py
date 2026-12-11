"""Cria o primeiro usuário admin da plataforma (sem tenant).

Uso: python -m app.scripts.criar_admin --email dono@plataforma.com --senha "..."
Sem os argumentos, pergunta interativamente.
"""
import argparse
import getpass

from sqlalchemy.orm import Session

from app.models.usuario import RoleUsuario, Usuario
from app.services import usuarios


class EmailDuplicado(ValueError):
    """Já existe um usuário com este e-mail; a mensagem é segura para exibir."""


def executar(session: Session, email: str, senha: str) -> Usuario:
    email = (email or "").strip().lower()
    if usuarios.obter_por_email(session, email) is not None:
        raise EmailDuplicado(f"Já existe um usuário com o e-mail '{email}'.")
    return usuarios.criar(session, email, senha, RoleUsuario.admin, tenant_id=None)


def _ler_argumentos() -> tuple[str, str]:
    parser = argparse.ArgumentParser(description="Cria o primeiro admin da plataforma.")
    parser.add_argument("--email")
    parser.add_argument("--senha")
    args = parser.parse_args()
    email = args.email or input("E-mail do admin: ").strip()
    senha = args.senha or getpass.getpass("Senha do admin: ")
    return email, senha


if __name__ == "__main__":
    from app.db.session import SessionLocal

    email, senha = _ler_argumentos()
    with SessionLocal() as s:
        try:
            usuario = executar(s, email, senha)
        except EmailDuplicado as exc:
            print(f"Erro: {exc}")
        else:
            s.commit()
            print(f"Admin criado: {usuario.email} (id={usuario.id})")
