"""Testes unitários para segurança Google OAuth2, AES-256-GCM e dependências."""

import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.infrastructure.security.dependencies import (
    get_google_client,
    get_session_service,
)
from src.infrastructure.security.google_client import GoogleOAuthClient
from src.infrastructure.security.session_service import AesGcmSessionTokenService


@pytest.mark.unit
@pytest.mark.security
def test_aes_gcm_session_token_create_verify_and_oauth_state() -> None:
    """Valida tokens de sessão e tokens state CSRF cifrados com AES-256-GCM.

    Vulnerabilidade prevenida: Falsificação de sessão, CSRF em callback OAuth e privilege escalation.
    Garantia de segurança: Tanto cookies de sessão quanto states OAuth são autenticados com AEAD
    AES-256-GCM e rejeitam expiração ou adulteração de bits.
    """
    secret = "minha-chave-secreta-muito-segura-32b"
    service = AesGcmSessionTokenService(secret_key=secret, ttl_seconds=3600)
    uid = uuid4()

    token = service.create_session_token(user_id=uid, email="aluno@universidade.br")
    payload = service.verify_session_token(token)
    assert payload is not None
    assert payload.user_id == uid
    assert payload.email == "aluno@universidade.br"

    state = service.create_oauth_state("/flashcards")
    assert service.verify_oauth_state(state) == "/flashcards"
    assert service.verify_oauth_state(state[:-3] + "XYZ") is None
    assert service.verify_oauth_state("corrompido") is None

    # Chave em bytes e erro de expiração/adulteração
    raw_service = AesGcmSessionTokenService(
        secret_key=b"0123456789abcdef0123456789abcdef", ttl_seconds=1
    )
    short_tok = raw_service.create_session_token(uid, "exp@test.com")
    exp_state = raw_service.create_oauth_state("/next")
    assert raw_service.verify_session_token(short_tok[:-4] + "AAAA") is None
    assert raw_service.verify_session_token("curto") is None
    time.sleep(1.1)
    assert raw_service.verify_session_token(short_tok) is None
    with patch("time.time", return_value=time.time() + 1000):
        assert raw_service.verify_oauth_state(exp_state) is None


@pytest.mark.unit
def test_google_oauth_client_flows_and_error_branches() -> None:
    """Valida geração de URL de consentimento, troca de código e verificação de ID Token."""
    client = GoogleOAuthClient(client_id="client-123", client_secret="secret-xyz")
    url = client.get_authorization_url(state="st-1", redirect_uri="https://app.test/auth/callback")
    assert "client_id=client-123" in url
    assert "state=st-1" in url

    class _FakeHttpxClient:
        def __init__(self, responses: list[object]) -> None:
            self._responses = responses

        def __enter__(self) -> "_FakeHttpxClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, *args: object, **kwargs: object) -> object:
            return self._responses.pop(0)

        def get(self, *args: object, **kwargs: object) -> object:
            return self._responses.pop(0)

    # Sucesso exchange_code_for_user_info
    ok_token = SimpleNamespace(status_code=200, json=lambda: {"access_token": "acc-1"})
    ok_info = SimpleNamespace(
        status_code=200,
        json=lambda: {
            "sub": "g-sub-1",
            "email": "user@example.com",
            "name": "Usuário",
            "picture": "https://img",
        },
    )
    with patch("httpx.Client", return_value=_FakeHttpxClient([ok_token, ok_info])):
        info = client.exchange_code_for_user_info("code-1", "http://cb")
    assert info.sub == "g-sub-1"
    assert info.email == "user@example.com"

    # Erros em exchange_code_for_user_info
    bad_token = SimpleNamespace(status_code=400, text="bad_code")
    with patch("httpx.Client", return_value=_FakeHttpxClient([bad_token])):
        with pytest.raises(ValueError, match="trocar código"):
            client.exchange_code_for_user_info("bad", "http://cb")

    bad_info = SimpleNamespace(status_code=401, text="unauth")
    with patch("httpx.Client", return_value=_FakeHttpxClient([ok_token, bad_info])):
        with pytest.raises(ValueError, match="userinfo"):
            client.exchange_code_for_user_info("code-1", "http://cb")

    # Sucesso e erros em verify_id_token
    ok_id = SimpleNamespace(
        status_code=200,
        json=lambda: {"aud": "client-123", "sub": "g-sub-2", "email": "b@example.com"},
    )
    with patch("httpx.Client", return_value=_FakeHttpxClient([ok_id])):
        info2 = client.verify_id_token("jwt-ok")
    assert info2.name == "b@example.com"

    bad_id = SimpleNamespace(status_code=400, text="expired")
    with patch("httpx.Client", return_value=_FakeHttpxClient([bad_id])):
        with pytest.raises(ValueError, match="ID Token"):
            client.verify_id_token("jwt-bad")

    wrong_aud = SimpleNamespace(status_code=200, json=lambda: {"aud": "other-app"})
    with patch("httpx.Client", return_value=_FakeHttpxClient([wrong_aud])):
        with pytest.raises(ValueError, match="Audience"):
            client.verify_id_token("jwt-wrong-aud")


@pytest.mark.unit
def test_security_dependencies_providers() -> None:
    """Valida resolução das dependências GoogleOAuthClient e AesGcmSessionTokenService."""
    assert isinstance(get_google_client(), GoogleOAuthClient)
    assert isinstance(get_session_service(), AesGcmSessionTokenService)
