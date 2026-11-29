"""Testes unitários dos handlers globais, rota raiz e observabilidade da aplicação FastAPI."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from src.domain.exceptions import (
    DeckNotFoundError,
    DuplicateEntityError,
    MediaValidationError,
    QuestionNotDueError,
    QuestionNotFoundError,
    ResourceOwnershipError,
    UnauthorizedError,
)
from src.infrastructure.config import Settings
from src.infrastructure.web.app import create_app


@pytest.fixture
def app_with_test_routes() -> Generator[TestClient, None, None]:
    app = create_app()

    @app.get("/api/test-ownership-error")
    def api_ownership() -> None:
        raise ResourceOwnershipError("Acesso proibido pela regra de posse")

    @app.get("/web/test-ownership-error")
    def web_ownership() -> None:
        raise ResourceOwnershipError("Acesso proibido pela regra de posse")

    @app.get("/api/test-unauthorized-error")
    def api_unauthorized() -> None:
        raise UnauthorizedError("Token expirado ou ausente")

    @app.get("/web/test-unauthorized-error")
    def web_unauthorized() -> None:
        raise UnauthorizedError("Token expirado ou ausente")

    @app.get("/api/test-entity-not-found")
    def api_not_found() -> None:
        raise DeckNotFoundError("Baralho não encontrado")

    @app.get("/web/test-entity-not-found")
    def web_not_found() -> None:
        raise QuestionNotFoundError("Pergunta não encontrada")

    @app.get("/api/test-duplicate")
    def api_duplicate() -> None:
        raise DuplicateEntityError("Item duplicado")

    @app.get("/web/test-duplicate")
    def web_duplicate() -> None:
        raise DuplicateEntityError("Item duplicado")

    @app.get("/api/test-bad-request")
    def api_bad_request() -> None:
        raise MediaValidationError("Arquivo inválido")

    @app.get("/web/test-question-not-due")
    def web_not_due() -> None:
        raise QuestionNotDueError("Pergunta ainda não vencida")

    @app.get("/api/test-unhandled-exception")
    def api_unhandled() -> None:
        raise RuntimeError("Crash inesperado")

    @app.get("/web/test-unhandled-exception")
    def web_unhandled() -> None:
        raise RuntimeError("Crash inesperado")

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.mark.unit
def test_exception_handlers_api_and_web(app_with_test_routes: TestClient) -> None:
    """Verifica todos os handlers de domínio e 500 para API JSON e rotas Web."""
    assert app_with_test_routes.get("/api/test-ownership-error").status_code == 403
    assert "403 Proibido" in app_with_test_routes.get("/web/test-ownership-error").text

    r_unauth_api = app_with_test_routes.get("/api/test-unauthorized-error")
    assert r_unauth_api.status_code == 401
    r_unauth_web = app_with_test_routes.get("/web/test-unauthorized-error", follow_redirects=False)
    assert r_unauth_web.status_code == 303
    assert r_unauth_web.headers["location"] == "/auth/login"

    assert app_with_test_routes.get("/api/test-entity-not-found").status_code == 404
    assert app_with_test_routes.get("/web/test-entity-not-found").status_code == 404

    assert app_with_test_routes.get("/api/test-duplicate").status_code == 409
    assert app_with_test_routes.get("/web/test-duplicate").status_code == 409

    assert app_with_test_routes.get("/api/test-bad-request").status_code == 400
    assert app_with_test_routes.get("/web/test-question-not-due").status_code == 400

    assert app_with_test_routes.get("/api/test-unhandled-exception").status_code == 500
    assert app_with_test_routes.get("/web/test-unhandled-exception").status_code == 500


@pytest.mark.unit
def test_health_root_redirect_and_settings(app_with_test_routes: TestClient) -> None:
    """Valida /health, /health/logs, redirecionamento raiz / e validações de Settings."""
    health = app_with_test_routes.get("/health")
    assert health.status_code == 200
    assert health.json()["algorithm"] == "FSRS-4.5"

    logs_json = app_with_test_routes.get("/health/logs")
    assert logs_json.status_code == 200
    assert "logs" in logs_json.json()

    logs_txt = app_with_test_routes.get("/health/logs?format=text")
    assert logs_txt.status_code == 200

    root_res = app_with_test_routes.get("/", follow_redirects=False)
    assert root_res.status_code == 303
    assert root_res.headers["location"] == "/auth/login"

    cfg = Settings(SECRET_KEY="x" * 32, ENVIRONMENT="production", MEDIA_STORAGE_BACKEND="database")
    assert cfg.MEDIA_STORAGE_BACKEND == "database"
