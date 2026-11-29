"""Testes unitários da entidade User (Google OAuth 2.0 / OIDC)."""

import pytest

from src.domain.entities import User
from src.domain.exceptions import (
    DomainValidationError,
    InvalidEmailError,
    InvalidGoogleSubError,
)


def test_user_creation_and_normalization() -> None:
    """Valida criação e normalização de e-mail, sub e avatar URL."""
    user = User(
        google_sub="  sub-123  ",
        email="  Estudante@Example.COM ",
        name="  Maria Silva  ",
        avatar_url="  https://example.com/a.png  ",
    )
    assert user.google_sub == "sub-123"
    assert user.email == "estudante@example.com"
    assert user.name == "Maria Silva"
    assert user.avatar_url == "https://example.com/a.png"

    user_empty_avatar = User(
        google_sub="sub-456",
        email="joao@example.com",
        name="João",
        avatar_url="   ",
    )
    assert user_empty_avatar.avatar_url is None


def test_user_validation_errors() -> None:
    """Rejeita google_sub vazio, e-mail inválido e nome fora do intervalo."""
    with pytest.raises(InvalidGoogleSubError):
        User(google_sub="   ", email="a@b.com", name="Ana")
    with pytest.raises(InvalidEmailError):
        User(google_sub="sub-1", email="email-invalido", name="Ana")
    with pytest.raises(DomainValidationError, match="Nome"):
        User(google_sub="sub-1", email="a@b.com", name="   ")
    with pytest.raises(DomainValidationError, match="150"):
        User(google_sub="sub-1", email="a@b.com", name="A" * 151)
