"""Testes de integração de exclusão de conta LGPD via API REST (/api/v1/auth/account)."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import SqlAlchemyUserRepository
from tests.integration.conftest import create_user_and_headers


def test_delete_account_api_removes_user_and_invalidates_token(
    client: TestClient,
    db_session: Session,
) -> None:
    """Exclui conta autenticada e impede reuso posterior do Bearer token."""
    user, headers = create_user_and_headers(db_session, email="del@example.com")

    res = client.delete("/api/v1/auth/account", headers=headers)
    assert res.status_code == 200
    assert "excluídos" in res.json()["message"]

    assert SqlAlchemyUserRepository(db_session).get_by_id(user.id) is None
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
