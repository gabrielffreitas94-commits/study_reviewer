"""Factory FastAPI e registro de rotas, middlewares e handlers globais."""

import html
import logging
import time
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles

from src.domain.entities import User
from src.domain.exceptions import (
    DomainValidationError,
    DuplicateEntityError,
    EntityNotFoundError,
    MediaValidationError,
    NoReviewToUndoError,
    QuestionNotDueError,
    ResourceOwnershipError,
    UnauthorizedError,
)
from src.infrastructure.config import settings
from src.infrastructure.logging import in_memory_log_handler
from src.infrastructure.security.dependencies import get_current_user_optional
from src.infrastructure.security.middleware import SecurityHeadersMiddleware

logger = logging.getLogger("study_reviewer")


def create_app() -> FastAPI:
    """Constrói e configura a aplicação FastAPI completa."""
    _ = in_memory_log_handler

    app = FastAPI(
        title=settings.APP_NAME,
        version="2.0.0",
        description="Study Reviewer — Flashcards FSRS-4.5 e Árvores RPG",
        docs_url="/docs" if settings.ENVIRONMENT != "production" else None,
        redoc_url="/redoc" if settings.ENVIRONMENT != "production" else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ALLOWED_ORIGINS,
        allow_origin_regex=settings.CORS_ALLOW_ORIGIN_REGEX,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(SecurityHeadersMiddleware)

    @app.middleware("http")
    async def request_logging_middleware(request: Request, call_next: Any) -> Response:
        start_time = time.perf_counter()
        response: Response = await call_next(request)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        logger.info(
            "%s %s -> %s (%.2fms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            extra={
                "http_method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response

    static_dir = Path(__file__).resolve().parent.parent.parent / "adapters" / "web" / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    from src.adapters.api.auth_controllers import api_auth_router
    from src.adapters.api.flashcard_controllers import api_flashcard_router
    from src.adapters.api.knowledge_controllers import api_knowledge_router
    from src.adapters.api.media_controllers import api_media_router
    from src.adapters.api.performance_controllers import api_performance_router
    from src.adapters.api.question_controllers import api_question_router
    from src.adapters.api.study_tree_controllers import (
        api_study_tree_compat_router,
        api_study_tree_router,
    )
    from src.adapters.web.auth_controllers import auth_router, privacy_router
    from src.adapters.web.flashcard_controllers import web_flashcard_router
    from src.adapters.web.performance_controllers import web_performance_router
    from src.adapters.web.question_controllers import web_question_router
    from src.adapters.web.study_tree_web_controllers import web_study_tree_router

    @app.exception_handler(ResourceOwnershipError)
    async def resource_ownership_handler(
        request: Request,
        exc: ResourceOwnershipError,
    ) -> Response:
        if request.url.path.startswith("/api/"):
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        safe_msg = html.escape(str(exc))
        body = (
            "<!DOCTYPE html><html><body style='background:#0f0b08;color:#f5ebd6;"
            "font-family:sans-serif;padding:2rem;'><h1>403 Proibido</h1>"
            f"<p>{safe_msg}</p><a href='/flashcards' style='color:#f0c869;'>"
            "Voltar aos Flashcards</a></body></html>"
        )
        return HTMLResponse(status_code=403, content=body)

    @app.exception_handler(UnauthorizedError)
    async def unauthorized_handler(request: Request, exc: UnauthorizedError) -> Response:
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=401,
                content={"detail": str(exc)},
                headers={"WWW-Authenticate": "Bearer"},
            )
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)

    @app.exception_handler(EntityNotFoundError)
    async def entity_not_found_handler(
        request: Request,
        exc: EntityNotFoundError,
    ) -> Response:
        if request.url.path.startswith("/api/"):
            return JSONResponse(status_code=404, content={"detail": str(exc)})
        safe_msg = html.escape(str(exc))
        body = (
            "<!DOCTYPE html><html><body style='background:#0f0b08;color:#f5ebd6;"
            "font-family:sans-serif;padding:2rem;'><h1>404 Não Encontrado</h1>"
            f"<p>{safe_msg}</p><a href='/flashcards' style='color:#f0c869;'>"
            "Voltar aos Flashcards</a></body></html>"
        )
        return HTMLResponse(status_code=404, content=body)

    @app.exception_handler(DuplicateEntityError)
    async def duplicate_entity_handler(
        request: Request,
        exc: DuplicateEntityError,
    ) -> Response:
        if request.url.path.startswith("/api/"):
            return JSONResponse(status_code=409, content={"detail": str(exc)})
        safe_msg = html.escape(str(exc))
        body = (
            "<!DOCTYPE html><html><body style='background:#0f0b08;color:#f5ebd6;"
            "font-family:sans-serif;padding:2rem;'><h1>409 Conflito</h1>"
            f"<p>{safe_msg}</p><a href='/flashcards' style='color:#f0c869;'>"
            "Voltar aos Flashcards</a></body></html>"
        )
        return HTMLResponse(status_code=409, content=body)

    @app.exception_handler(QuestionNotDueError)
    @app.exception_handler(NoReviewToUndoError)
    @app.exception_handler(MediaValidationError)
    @app.exception_handler(DomainValidationError)
    async def domain_bad_request_handler(request: Request, exc: Exception) -> Response:
        if request.url.path.startswith("/api/"):
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        safe_msg = html.escape(str(exc))
        body = (
            "<!DOCTYPE html><html><body style='background:#0f0b08;color:#f5ebd6;"
            "font-family:sans-serif;padding:2rem;'><h1>400 Requisição Inválida</h1>"
            f"<p>{safe_msg}</p><a href='/flashcards' style='color:#f0c869;'>"
            "Voltar aos Flashcards</a></body></html>"
        )
        return HTMLResponse(status_code=400, content=body)

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception) -> Response:
        logger.exception(
            "Erro interno não tratado ao processar %s %s: %s",
            request.method,
            request.url.path,
            exc,
        )
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=500,
                content={"detail": "Ocorreu um erro interno inesperado no servidor."},
            )
        body = (
            "<!DOCTYPE html><html><body style='background:#0f0b08;color:#f5ebd6;"
            "font-family:sans-serif;padding:2rem;'><h1>500 Erro Interno</h1>"
            "<p>Ocorreu um erro inesperado. Tente novamente em instantes.</p>"
            "<a href='/flashcards' style='color:#f0c869;'>"
            "Voltar aos Flashcards</a></body></html>"
        )
        return HTMLResponse(status_code=500, content=body)

    app.include_router(auth_router)
    app.include_router(privacy_router)
    app.include_router(api_auth_router)
    app.include_router(api_media_router)
    app.include_router(api_flashcard_router)
    app.include_router(web_flashcard_router)
    app.include_router(web_question_router)
    app.include_router(api_question_router)
    app.include_router(api_knowledge_router)
    app.include_router(web_performance_router)
    app.include_router(api_performance_router)
    app.include_router(api_study_tree_router)
    app.include_router(api_study_tree_compat_router)
    app.include_router(web_study_tree_router)

    @app.get("/", include_in_schema=False)
    def root_redirect(
        current_user: User | None = Depends(get_current_user_optional),
    ) -> RedirectResponse:
        target = "/flashcards" if current_user is not None else "/auth/login"
        return RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)

    @app.get("/health", tags=["Health"])
    async def health_check() -> dict[str, str]:
        """Endpoint público de monitoramento de integridade e liveness."""
        storage = "sqlite" if settings.DATABASE_URL.startswith("sqlite") else "postgresql"
        return {
            "status": "healthy",
            "app": settings.APP_NAME,
            "environment": settings.ENVIRONMENT,
            "storage": storage,
            "algorithm": "FSRS-4.5",
        }

    @app.get("/health/logs", tags=["Health"])
    async def get_recent_logs(
        limit: int = 100,
        format: str = "json",
    ) -> Response:
        """Retorna os logs mais recentes em memória para observabilidade."""
        logs = in_memory_log_handler.get_logs(limit=limit)
        if format == "text":
            lines = [
                f"[{entry['datetime']}] [{entry['level']}] [{entry['logger']}] {entry['message']}"
                for entry in logs
            ]
            return PlainTextResponse("\n".join(lines))
        return JSONResponse(
            content={
                "environment": settings.ENVIRONMENT,
                "total_buffered": len(in_memory_log_handler.buffer),
                "limit": limit,
                "logs": logs,
            }
        )

    return app


app = create_app()
