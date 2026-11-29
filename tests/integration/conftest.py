"""Fixtures compartilhadas para testes de integração SQLite em memória + TestClient."""

from collections.abc import Generator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.adapters.persistence import models as _models  # noqa: F401
from src.adapters.persistence.repositories import SqlAlchemyUserRepository
from src.adapters.storage.media_storage import LocalMediaStorageAdapter, get_media_storage
from src.application.dto.auth_dto import GoogleUserInfoDTO
from src.domain.entities import User
from src.infrastructure.database import Base, get_db
from src.infrastructure.security.dependencies import get_google_client, get_session_service
from src.infrastructure.web.app import create_app


class StubGoogleClient:
    """Stub determinístico de IGoogleAuthClient para testes de integração."""

    def __init__(self) -> None:
        self.next_user = GoogleUserInfoDTO(
            sub="sub-int-1",
            email="rpg@example.com",
            name="Desbravador",
            avatar_url="https://example.com/a.png",
        )

    def get_authorization_url(self, state: str, redirect_uri: str) -> str:
        return (
            f"https://accounts.google.com/o/oauth2/auth?state={state}&redirect_uri={redirect_uri}"
        )

    def exchange_code_for_user_info(self, code: str, redirect_uri: str) -> GoogleUserInfoDTO:
        _ = (code, redirect_uri)
        return self.next_user

    def verify_id_token(self, id_token: str) -> GoogleUserInfoDTO:
        _ = id_token
        return self.next_user


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """Cria banco SQLite em memória isolado com FK habilitada."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: Any, connection_record: Any) -> None:
        _ = connection_record
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def stub_google_client() -> StubGoogleClient:
    """Instância mutável do cliente Google stub para cenários de autenticação."""
    return StubGoogleClient()


@pytest.fixture
def local_media_storage(tmp_path: Path) -> LocalMediaStorageAdapter:
    """Armazenamento local isolado em diretório temporário do pytest."""
    return LocalMediaStorageAdapter(base_dir=tmp_path)


@pytest.fixture
def client(
    db_session: Session,
    local_media_storage: LocalMediaStorageAdapter,
    stub_google_client: StubGoogleClient,
) -> Generator[TestClient, None, None]:
    """Cliente FastAPI conectado ao SQLite em memória e armazenamento local isolado."""
    app = create_app()

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_media_storage] = lambda: local_media_storage
    app.dependency_overrides[get_google_client] = lambda: stub_google_client

    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def create_user_and_headers(
    db_session: Session,
    email: str | None = None,
    name: str = "Estudante",
) -> tuple[User, dict[str, str]]:
    """Cria usuário autenticado no DB e retorna headers Bearer + token cookie."""
    uid_hex = uuid4().hex[:8]
    user = User(
        google_sub=f"sub-{uid_hex}",
        email=email or f"user_{uid_hex}@example.com",
        name=name,
        avatar_url="https://example.com/avatar.png",
    )
    SqlAlchemyUserRepository(db_session).save(user)
    db_session.commit()
    token = get_session_service().create_session_token(user.id, user.email)
    return user, {"Authorization": f"Bearer {token}"}
