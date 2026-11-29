"""Testes de integração da API REST de Autenticação Google OAuth2 / OIDC."""

from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import StubGoogleClient, create_user_and_headers


def test_google_auth_api_login_me_and_logout(
    client: TestClient,
    db_session: Session,
    stub_google_client: StubGoogleClient,
) -> None:
    """Valida troca de code/id_token por Bearer token, /me e /logout."""
    res = client.post("/api/v1/auth/google", json={"code": "auth-code-123"})
    assert res.status_code == 200
    body = res.json()
    token = body["access_token"]
    assert body["user"]["email"] == "rpg@example.com"

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "rpg@example.com"

    logout = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert logout.status_code == 200

    # Autenticação sem code ou id_token -> 400
    bad = client.post("/api/v1/auth/google", json={})
    assert bad.status_code == 400

    # Falha externa do cliente Google -> 401
    with patch.object(stub_google_client, "verify_id_token", side_effect=ValueError("invalid jwt")):
        unauth = client.post("/api/v1/auth/google", json={"id_token": "bad"})
        assert unauth.status_code == 401

    # /me com token inválido
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": "Bearer wrong"}).status_code == 401
    )

    # Provisionado anteriormente -> também funciona via cookie
    _, headers = create_user_and_headers(db_session, email="other@example.com")
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    _ = SimpleNamespace
