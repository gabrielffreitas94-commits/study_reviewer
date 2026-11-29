"""Middleware de cabeçalhos de segurança HTTP (Camada 4 - Infraestrutura)."""

from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adiciona cabeçalhos de segurança defensivos a todas as respostas HTTP."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)

        # Prevenção de MIME-sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"

        # Prevenção de Clickjacking
        response.headers["X-Frame-Options"] = "DENY"

        # Controle de Referrer
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Permite captura de áudio via microfone apenas na própria origem (gravação de flashcards)
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(self), camera=()"

        # CSP permitindo assets locais, blob URLs e S3 Presigned URLs
        response.headers["Content-Security-Policy"] = (
            "default-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
            "connect-src 'self' https://*.amazonaws.com; "
            "img-src 'self' data: blob: https://*.amazonaws.com https://*.googleusercontent.com; "
            "media-src 'self' data: blob: https://*.amazonaws.com; "
            "font-src 'self' data:;"
        )

        return response
