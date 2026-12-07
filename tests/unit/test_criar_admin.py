import pytest

from app.models.usuario import RoleUsuario, Usuario
from app.scripts.criar_admin import EmailDuplicado, executar


def test_executar_cria_admin_sem_tenant(session):
    usuario = executar(session, "dono@plataforma.com", "senha-bem-forte-123")
    session.commit()
    assert usuario.role == RoleUsuario.admin
    assert usuario.tenant_id is None
    assert usuario.senha_hash != "senha-bem-forte-123"

    salvo = session.query(Usuario).filter_by(email="dono@plataforma.com").one()
    assert salvo.role == RoleUsuario.admin


def test_executar_rejeita_email_duplicado(session, usuario_admin):
    with pytest.raises(EmailDuplicado):
        executar(session, usuario_admin.email, "outra-senha-forte-123")
