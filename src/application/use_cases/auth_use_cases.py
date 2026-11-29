"""Casos de uso de Autenticação via Google OAuth2 / OIDC e Gestão de Conta (LGPD)."""

import logging
from uuid import UUID

from src.application.dto.auth_dto import (
    AuthResultDTO,
    GoogleAuthInputDTO,
    GoogleUserInfoDTO,
    UserDTO,
)
from src.application.ports.auth import IGoogleAuthClient, ISessionTokenService
from src.application.ports.repositories import IUserRepository
from src.domain.entities import User
from src.domain.exceptions import (
    DomainValidationError,
    EntityNotFoundError,
    UnauthorizedError,
)

logger = logging.getLogger("study_reviewer.auth")


class AuthenticateWithGoogleUseCase:
    """Caso de uso para autenticação via Google OAuth2 / OIDC com JIT Provisioning."""

    def __init__(
        self,
        google_client: IGoogleAuthClient,
        user_repo: IUserRepository,
        token_service: ISessionTokenService,
    ) -> None:
        self._google_client = google_client
        self._user_repo = user_repo
        self._token_service = token_service

    def execute(self, input_dto: GoogleAuthInputDTO) -> AuthResultDTO:
        """Valida o código/token Google, sincroniza o usuário e emite token de sessão."""
        user_info: GoogleUserInfoDTO
        if input_dto.code:
            user_info = self._google_client.exchange_code_for_user_info(
                code=input_dto.code,
                redirect_uri=input_dto.redirect_uri,
            )
        elif input_dto.id_token:
            user_info = self._google_client.verify_id_token(input_dto.id_token)
        else:
            raise DomainValidationError(
                "Código ou ID Token do Google é obrigatório para autenticação."
            )

        user = self._user_repo.get_by_google_sub(user_info.sub)
        is_new_user = False

        if user is None:
            user = self._user_repo.get_by_email(user_info.email)

        if user is None:
            user = User(
                google_sub=user_info.sub,
                email=user_info.email,
                name=user_info.name,
                avatar_url=user_info.avatar_url,
            )
            self._user_repo.save(user)
            is_new_user = True
        else:
            changed = False
            if user.google_sub != user_info.sub:
                user.google_sub = user_info.sub
                changed = True
            if user_info.name and user.name != user_info.name:
                user.name = user_info.name.strip()
                changed = True
            if user_info.avatar_url is not None and user.avatar_url != user_info.avatar_url:
                user.avatar_url = user_info.avatar_url.strip() or None
                changed = True
            if changed:
                self._user_repo.save(user)

        session_token = self._token_service.create_session_token(
            user_id=user.id,
            email=user.email,
        )

        return AuthResultDTO(
            user_id=user.id,
            email=user.email,
            name=user.name,
            avatar_url=user.avatar_url,
            session_token=session_token,
            is_new_user=is_new_user,
        )


class GetCurrentUserUseCase:
    """Caso de uso para resolução do usuário ativo a partir do token de sessão."""

    def __init__(
        self,
        token_service: ISessionTokenService,
        user_repo: IUserRepository,
    ) -> None:
        self._token_service = token_service
        self._user_repo = user_repo

    def execute(self, token: str) -> UserDTO:
        """Decifra o token de sessão e retorna o perfil resumido do estudante."""
        payload = self._token_service.verify_session_token(token)
        if payload is None:
            raise UnauthorizedError("Sessão inválida ou expirada.")

        user = self._user_repo.get_by_id(payload.user_id)
        if user is None:
            raise UnauthorizedError("Usuário da sessão não encontrado no sistema.")

        return UserDTO(
            id=user.id,
            email=user.email,
            name=user.name,
            avatar_url=user.avatar_url,
            created_at=user.created_at,
        )


class LogoutUseCase:
    """Caso de uso para encerramento de sessão."""

    def __init__(self, token_service: ISessionTokenService) -> None:
        self._token_service = token_service

    def execute(self, token: str) -> None:
        """Encerra a sessão stateless (remoção primária do cookie ocorre na camada web)."""
        _ = token


class DeleteAccountUseCase:
    """Caso de uso para exclusão de conta e dados pessoais (LGPD Art. 18).

    A exclusão em cascata remove baralhos, flashcards, árvores, perguntas, progressos
    e materiais de conhecimento, mantendo os logs de auditoria anonimizados
    (user_id = NULL) para estatísticas agregadas sob o Art. 16, IV da LGPD.
    """

    def __init__(
        self,
        user_repo: IUserRepository,
        session_token_service: ISessionTokenService | None = None,
    ) -> None:
        self._user_repo = user_repo
        self._session_token_service = session_token_service

    def execute(self, user_id: UUID) -> None:
        """Exclui fisicamente a conta do estudante autenticado."""
        user = self._user_repo.get_by_id(user_id)
        if user is None:
            raise EntityNotFoundError("Usuário não encontrado.")

        self._user_repo.delete(user_id)
        logger.info(
            "Conta de usuário excluída com sucesso",
            extra={
                "event": "account_deleted",
                "user_id": str(user_id),
            },
        )
