"""Implementação de IMediaStorage em disco local e Amazon S3 (Clean Architecture - Camada 3)."""

import asyncio
from pathlib import Path
from typing import Any
from urllib.parse import quote

import boto3
from botocore.exceptions import ClientError

from src.application.ports.media_storage import (
    IMediaStorage,
    build_local_media_get_url,
    normalize_mime_type,
    validate_media_key_format,
)
from src.domain.exceptions import EntityNotFoundError, MediaValidationError
from src.infrastructure.config import settings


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


class S3MediaStorageAdapter:
    """Armazenamento privado em Amazon S3 com URLs pré-assinadas."""

    def __init__(
        self,
        bucket_name: str,
        region_name: str | None = None,
        s3_client: Any = None,
    ) -> None:
        if not bucket_name.strip():
            raise MediaValidationError("Nome do bucket S3 não pode ser vazio.")
        self._bucket_name = bucket_name.strip()
        self._region_name = region_name or settings.effective_aws_region
        self._client = s3_client or boto3.client("s3", region_name=self._region_name)

    @property
    def backend_name(self) -> str:
        """Identificador do backend S3."""
        return "s3"

    async def put_bytes(self, key: str, data: bytes, mime_type: str) -> str:
        """Envia bytes para o bucket S3 privado."""
        cleaned = validate_media_key_format(key)
        base_mime = normalize_mime_type(mime_type)

        def _put() -> None:
            self._client.put_object(
                Bucket=self._bucket_name,
                Key=cleaned,
                Body=data,
                ContentType=base_mime,
            )

        await asyncio.to_thread(_put)
        return cleaned

    async def get_bytes(self, key: str) -> bytes:
        """Baixa bytes de objeto privado no S3."""
        cleaned = validate_media_key_format(key)

        def _get() -> bytes:
            try:
                response = self._client.get_object(Bucket=self._bucket_name, Key=cleaned)
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code in {"NoSuchKey", "404", "NotFound"}:
                    raise EntityNotFoundError("Arquivo de mídia não encontrado no S3.") from exc
                raise
            body = response["Body"].read()
            return bytes(body)

        return await asyncio.to_thread(_get)

    async def delete_object(self, key: str) -> None:
        """Exclui objeto do S3 de forma idempotente."""
        cleaned = validate_media_key_format(key)

        def _delete() -> None:
            self._client.delete_object(Bucket=self._bucket_name, Key=cleaned)

        await asyncio.to_thread(_delete)

    async def create_presigned_put_url(
        self,
        key: str,
        mime_type: str,
        expires_in: int = 300,
    ) -> str:
        """Gera URL pré-assinada PUT no S3 restrita ao Content-Type validado."""
        cleaned = validate_media_key_format(key)
        base_mime = normalize_mime_type(mime_type)

        def _presign_put() -> str:
            return str(
                self._client.generate_presigned_url(
                    "put_object",
                    Params={
                        "Bucket": self._bucket_name,
                        "Key": cleaned,
                        "ContentType": base_mime,
                    },
                    ExpiresIn=expires_in,
                    HttpMethod="PUT",
                )
            )

        return await asyncio.to_thread(_presign_put)

    async def create_presigned_get_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        """Gera URL pré-assinada GET no S3 com expiração configurável."""
        cleaned = validate_media_key_format(key)

        def _presign_get() -> str:
            return str(
                self._client.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": self._bucket_name, "Key": cleaned},
                    ExpiresIn=expires_in,
                    HttpMethod="GET",
                )
            )

        return await asyncio.to_thread(_presign_get)


def get_media_storage() -> IMediaStorage:
    """Fábrica padrão que instancia S3 ou Disco Local segundo as configurações."""
    backend = settings.MEDIA_STORAGE_BACKEND.strip().lower()
    if backend == "s3":
        if not settings.MEDIA_S3_BUCKET.strip():
            raise ValueError("MEDIA_S3_BUCKET é obrigatório quando MEDIA_STORAGE_BACKEND=s3.")
        return S3MediaStorageAdapter(
            bucket_name=settings.MEDIA_S3_BUCKET,
            region_name=settings.effective_aws_region,
        )
    return LocalMediaStorageAdapter(base_dir=settings.LOCAL_MEDIA_DIR)
