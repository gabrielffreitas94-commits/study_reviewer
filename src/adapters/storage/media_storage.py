"""Implementação de IMediaStorage em disco local e banco relacional (Camada 3 - Adaptadores)."""

import asyncio
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

from fastapi import Depends
from sqlalchemy.orm import Session

from src.adapters.persistence.models import MediaObjectModel
from src.application.ports.media_storage import (
    IMediaStorage,
    build_local_media_get_url,
    normalize_mime_type,
    validate_media_key_format,
)
from src.domain.exceptions import EntityNotFoundError, MediaValidationError
from src.infrastructure.config import settings
from src.infrastructure.database import get_db


class LocalMediaStorageAdapter:
    """Armazenamento local em disco com contenção estrita contra Path Traversal."""

    def __init__(self, base_dir: str | Path | None = None) -> None:
        raw_dir = base_dir if base_dir is not None else settings.LOCAL_MEDIA_DIR
        self._base_dir = Path(raw_dir).resolve()
        self._base_dir.mkdir(parents=True, exist_ok=True)

    @property
    def backend_name(self) -> str:
        """Identificador do backend local."""
        return "local"

    def _resolve_safe_path(self, key: str) -> Path:
        cleaned = validate_media_key_format(key)
        target = (self._base_dir / cleaned).resolve()
        if not target.is_relative_to(self._base_dir) or target == self._base_dir:
            raise MediaValidationError("Caminho de mídia fora do diretório permitido.")
        return target

    async def put_bytes(self, key: str, data: bytes, mime_type: str) -> str:
        """Salva bytes no diretório local validado."""
        _ = normalize_mime_type(mime_type)
        target = self._resolve_safe_path(key)

        def _write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        await asyncio.to_thread(_write)
        return validate_media_key_format(key)

    async def get_bytes(self, key: str) -> bytes:
        """Lê bytes do disco local, lançando EntityNotFoundError se ausente."""
        target = self._resolve_safe_path(key)

        def _read() -> bytes:
            if not target.is_file():
                raise EntityNotFoundError("Arquivo de mídia não encontrado.")
            return target.read_bytes()

        return await asyncio.to_thread(_read)

    async def delete_object(self, key: str) -> None:
        """Remove arquivo local de forma idempotente."""
        target = self._resolve_safe_path(key)

        def _delete() -> None:
            if target.is_file():
                target.unlink()

        await asyncio.to_thread(_delete)

    async def create_presigned_put_url(
        self,
        key: str,
        mime_type: str,
        expires_in: int = 300,
    ) -> str:
        """Retorna endpoint local para envio direto via HTTP PUT."""
        _ = (mime_type, expires_in)
        cleaned = validate_media_key_format(key)
        return f"/api/v1/media/upload?key={quote(cleaned, safe='/')}"

    async def create_presigned_get_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        """Retorna URL local autenticada para download da mídia."""
        _ = expires_in
        cleaned = validate_media_key_format(key)
        return build_local_media_get_url(cleaned)


class DatabaseMediaStorageAdapter:
    """Armazenamento privado de mídias no PostgreSQL (Neon Free Tier) ou SQLite."""

    def __init__(self, session: Session) -> None:
        self._session = session

    @property
    def backend_name(self) -> str:
        """Identificador do backend relacional."""
        return "database"

    @staticmethod
    def _extract_owner_id(cleaned_key: str) -> UUID:
        parts = cleaned_key.split("/")
        if len(parts) < 3 or parts[0] != "users":
            raise MediaValidationError("Chave de mídia deve iniciar com 'users/<uuid>/'.")
        try:
            return UUID(parts[1])
        except ValueError as exc:
            raise MediaValidationError(
                "Identificador de usuário inválido na chave de mídia."
            ) from exc

    async def put_bytes(self, key: str, data: bytes, mime_type: str) -> str:
        """Persiste ou atualiza bytes da mídia na tabela media_objects."""
        cleaned = validate_media_key_format(key)
        base_mime = normalize_mime_type(mime_type)
        owner_id = self._extract_owner_id(cleaned)

        existing = self._session.get(MediaObjectModel, cleaned)
        if existing is not None:
            existing.mime_type = base_mime
            existing.size_bytes = len(data)
            existing.data = data
        else:
            self._session.add(
                MediaObjectModel(
                    key=cleaned,
                    owner_id=owner_id,
                    mime_type=base_mime,
                    size_bytes=len(data),
                    data=data,
                )
            )
        self._session.flush()
        self._session.commit()
        return cleaned

    async def get_bytes(self, key: str) -> bytes:
        """Recupera os bytes da mídia armazenada no banco de dados."""
        cleaned = validate_media_key_format(key)
        row = self._session.get(MediaObjectModel, cleaned)
        if row is None:
            raise EntityNotFoundError("Arquivo de mídia não encontrado.")
        return bytes(row.data)

    async def delete_object(self, key: str) -> None:
        """Remove a mídia do banco de dados de forma idempotente."""
        cleaned = validate_media_key_format(key)
        row = self._session.get(MediaObjectModel, cleaned)
        if row is not None:
            self._session.delete(row)
            self._session.flush()
            self._session.commit()

    async def create_presigned_put_url(
        self,
        key: str,
        mime_type: str,
        expires_in: int = 300,
    ) -> str:
        """Retorna endpoint autenticado PUT para envio direto dos bytes ao banco."""
        _ = (normalize_mime_type(mime_type), expires_in)
        cleaned = validate_media_key_format(key)
        return f"/api/v1/media/upload?key={quote(cleaned, safe='/')}"

    async def create_presigned_get_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        """Retorna endpoint autenticado GET para leitura segura da mídia no banco."""
        _ = expires_in
        cleaned = validate_media_key_format(key)
        return build_local_media_get_url(cleaned)


def get_media_storage(db: Session = Depends(get_db)) -> IMediaStorage:
    """Fábrica padrão que instancia Banco Relacional (Neon/SQLite) ou Disco Local."""
    backend = settings.MEDIA_STORAGE_BACKEND.strip().lower()
    env = settings.ENVIRONMENT.strip().lower()
    if backend == "database" or (not backend and env in {"production", "staging"}):
        return DatabaseMediaStorageAdapter(session=db)
    return LocalMediaStorageAdapter(base_dir=settings.LOCAL_MEDIA_DIR)
