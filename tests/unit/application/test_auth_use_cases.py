"""Testes unitários dos casos de uso de Autenticação Google OAuth e Conta LGPD."""

from uuid import uuid4

import pytest

from src.application.dto.auth_dto import GoogleAuthInputDTO, GoogleUserInfoDTO
from src.application.use_cases.auth_use_cases import (
    AuthenticateWithGoogleUseCase,
    DeleteAccountUseCase,
    GetCurrentUserUseCase,
    LogoutUseCase,
)
from src.domain.entities import User
from src.domain.exceptions import (
    DomainValidationError,
    EntityNotFoundError,
    UnauthorizedError,
)
from tests.unit.application.fakes import (
    FakeGoogleAuthClient,
    FakeSessionTokenService,
    FakeUserRepository,
)


def test_authenticate_with_google_jit_provisioning_and_profile_sync() -> None:
    """Cria usuário via code JIT, sincroniza perfil via email link/sub e retorna token."""
    user_repo = FakeUserRepository()
    token_svc = FakeSessionTokenService()
    google_client = FakeGoogleAuthClient()
    uc = AuthenticateWithGoogleUseCase(google_client, user_repo, token_svc)

    # Primeiro login JIT via authorization code
    res1 = uc.execute(GoogleAuthInputDTO(code="auth-code-123", redirect_uri="http://localhost/cb"))
    assert res1.is_new_user is True
    assert res1.email == "student@example.com"

    # Re-login via id_token atualizando nome e avatar
    google_client.user_info = GoogleUserInfoDTO(
        sub="google-sub-1",
        email="student@example.com",
        name="Novo Nome",
        avatar_url="https://example.com/new.png",
    )
    res2 = uc.execute(GoogleAuthInputDTO(id_token="jwt-id-token"))
    assert res2.is_new_user is False
    assert res2.name == "Novo Nome"
    assert res2.avatar_url == "https://example.com/new.png"

    # Vinculação por e-mail quando google_sub muda
    pre_user = User(google_sub="legacy-sub", email="merge@example.com", name="Antigo")
    user_repo.save(pre_user)
    google_client.user_info = GoogleUserInfoDTO(
        sub="new-sub-999",
        email="merge@example.com",
        name="Antigo",
        avatar_url="   ",
    )
    uc.execute(GoogleAuthInputDTO(code="code-merge", redirect_uri="http://localhost/cb"))
    merged = user_repo.get_by_id(pre_user.id)
    assert merged is not None
    assert merged.google_sub == "new-sub-999"

    # Sem alterações
    uc.execute(GoogleAuthInputDTO(code="code-same", redirect_uri="http://localhost/cb"))


def test_authenticate_without_code_or_id_token_raises() -> None:
    """Exige code ou id_token para autenticação Google."""
    uc = AuthenticateWithGoogleUseCase(
        FakeGoogleAuthClient(), FakeUserRepository(), FakeSessionTokenService()
    )
    with pytest.raises(DomainValidationError):
        uc.execute(GoogleAuthInputDTO())


def test_get_current_user_logout_and_delete_account() -> None:
    """Valida resolução de usuário por token, logout e exclusão física LGPD."""
    user_repo = FakeUserRepository()
    token_svc = FakeSessionTokenService()
    user = User(google_sub="sub-a", email="a@example.com", name="Ana")
    user_repo.save(user)

    token = token_svc.create_session_token(user.id, user.email)
    dto = GetCurrentUserUseCase(token_svc, user_repo).execute(token)
    assert dto.id == user.id

    with pytest.raises(UnauthorizedError):
        GetCurrentUserUseCase(token_svc, user_repo).execute("invalid-token")

    LogoutUseCase(token_svc).execute(token)

    DeleteAccountUseCase(user_repo, token_svc).execute(user.id)
    with pytest.raises(UnauthorizedError):
        GetCurrentUserUseCase(token_svc, user_repo).execute(token)
    with pytest.raises(EntityNotFoundError):
        DeleteAccountUseCase(user_repo).execute(uuid4())
