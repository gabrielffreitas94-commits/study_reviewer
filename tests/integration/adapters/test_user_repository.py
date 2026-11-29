"""Testes de integração do SqlAlchemyUserRepository."""

from uuid import uuid4

from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import SqlAlchemyUserRepository
from src.domain.entities import User


def test_sqlalchemy_user_repository_crud(db_session: Session) -> None:
    """Valida criação, busca por ID/sub/e-mail, atualização e exclusão de usuário."""
    repo = SqlAlchemyUserRepository(db_session)
    user = User(
        google_sub="google-sub-u1",
        email="u1@example.com",
        name="Usuário Um",
        avatar_url="https://example.com/u1.png",
    )
    repo.save(user)
    db_session.commit()

    assert repo.get_by_id(user.id) is not None
    assert repo.get_by_google_sub("google-sub-u1") is not None
    by_email = repo.get_by_email("U1@EXAMPLE.COM")
    assert by_email is not None
    assert by_email.id == user.id

    user.name = "Usuário Atualizado"
    repo.save(user)
    db_session.commit()
    fetched = repo.get_by_id(user.id)
    assert fetched is not None
    assert fetched.name == "Usuário Atualizado"

    repo.delete(user.id)
    repo.delete(uuid4())
    db_session.commit()
    assert repo.get_by_id(user.id) is None
