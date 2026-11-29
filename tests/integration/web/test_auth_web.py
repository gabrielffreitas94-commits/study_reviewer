"""Testes de integração Web de Google OAuth2, CSRF state, Privacidade e LGPD."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import StubGoogleClient, create_user_and_headers


@pytest.mark.security
def test_oauth_web_login_callback_and_csrf_state_validation(
    client: TestClient,
    stub_google_client: StubGoogleClient,
) -> None:
    """
    Vulnerabilidade prevenida: CSRF no callback OAuth2 e Open Redirect (CWE-601).
    Garantia de segurança: State ausente, adulterado ou divergente do cookie é bloqueado com HTTP 400
    e parâmetros next externos (https://evil.com) são sanitizados para rotas internas (/flashcards).
    """
    login_page = client.get("/auth/login?next=https://evil.com")
    assert login_page.status_code == 200
    assert "Continuar com o Google" in login_page.text

    # Redireciona ao Google com state CSRF no cookie
    redir = client.get("/auth/google?next=//evil.com", follow_redirects=False)
    assert redir.status_code == 303
    assert "accounts.google.com" in redir.headers["location"]
    oauth_cookie = redir.cookies.get("oauth_state")
    assert oauth_cookie is not None
    raw_state = oauth_cookie.strip('"')

    # State ausente/inválido/divergente rejeitado
    assert client.get("/auth/callback?code=abc").status_code == 400
    assert (
        client.get("/auth/callback?code=abc&state=forged", follow_redirects=False).status_code
        == 400
    )
    client.cookies.set("oauth_state", raw_state)
    assert (
        client.get("/auth/callback?code=abc&state=different", follow_redirects=False).status_code
        == 400
    )

    # Callback válido grava cookie session_token e redireciona para /flashcards (Open Redirect neutralizado)
    client.cookies.set("oauth_state", raw_state)
    cb = client.get(
        "/auth/callback",
        params={"code": "ok", "state": raw_state},
        follow_redirects=False,
    )
    assert cb.status_code == 303
    assert cb.headers["location"] == "/flashcards"
    assert cb.cookies.get("session_token") is not None

    # Callback com erro retornado pelo Google redireciona com erro para /auth/login
    cb_err = client.get("/auth/callback?error=access_denied", follow_redirects=False)
    assert cb_err.status_code == 303
    assert "/auth/login?error=" in cb_err.headers["location"]

    # Usuário já logado acessando /auth/login redireciona
    client.cookies.set("session_token", cb.cookies.get("session_token") or "")
    already = client.get("/auth/login?next=/performance", follow_redirects=False)
    assert already.status_code == 303
    assert already.headers["location"] == "/performance"

    # Logout limpa cookie
    out = client.post("/auth/logout", follow_redirects=False)
    assert out.status_code == 303
    assert out.headers["location"] == "/auth/login"
    _ = stub_google_client


def test_privacy_and_account_deletion_pages(client: TestClient, db_session: Session) -> None:
    """Valida rotas de Política de Privacidade, redirecionamentos e formulário LGPD."""
    assert client.get("/privacy").status_code == 200
    assert client.get("/auth/privacy", follow_redirects=False).status_code == 301
    assert client.get("/auth/account-deletion-request", follow_redirects=False).status_code == 301

    page = client.get("/privacy/account-deletion-request")
    assert page.status_code == 200

    user, headers = create_user_and_headers(db_session, email="lgpd@example.com")
    _ = headers
    sub = client.post(
        "/privacy/account-deletion-request",
        data={"email": user.email, "confirmation": "yes"},
    )
    assert sub.status_code == 200
