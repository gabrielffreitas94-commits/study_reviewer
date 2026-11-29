"""Portas e validadores de mídia para Flashcards (Clean Architecture - Camada 2)."""

from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote
from uuid import UUID, uuid4

from src.domain.entities import (
    ALLOWED_AUDIO_MIMES,
    ALLOWED_IMAGE_MIMES,
    MAX_AUDIO_BYTES,
    MAX_IMAGE_BYTES,
)
from src.domain.exceptions import MediaValidationError, ResourceOwnershipError

MAX_APKG_BYTES: int = 100 * 1024 * 1024  # 100 MB

ALLOWED_APKG_MIMES: frozenset[str] = frozenset(
    {
        "application/zip",
        "application/x-zip-compressed",
        "application/octet-stream",
        "application/apkg",
    }
)

_MIME_TO_EXTENSION: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "audio/webm": ".webm",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "application/zip": ".apkg",
    "application/x-zip-compressed": ".apkg",
    "application/octet-stream": ".apkg",
    "application/apkg": ".apkg",
}


@dataclass(frozen=True, slots=True)
class PresignedUploadSpec:
    """Especificação retornada ao cliente para envio de mídia (Banco Relacional ou API local)."""

    key: str
    upload_url: str
    method: str
    content_type: str
    preview_url: str
    expires_in: int


def normalize_mime_type(mime_type: str) -> str:
    """Remove parâmetros extras de MIME type (ex.: ';codecs=opus') e normaliza em minúsculas."""
    return mime_type.split(";", 1)[0].strip().lower()


def validate_media_payload(
    media_type: str,
    mime_type: str,
    size_bytes: int,
    filename: str = "upload",
) -> tuple[str, str]:
    """Valida tipo, MIME e tamanho de mídia para upload (imagem, áudio ou .apkg).

    Returns:
        Tupla ``(media_type_normalizado, mime_type_base)``.
    """
    normalized_type = media_type.strip().lower()
    base_mime = normalize_mime_type(mime_type)
    clean_name = filename.strip()
    if not clean_name:
        raise MediaValidationError("Nome do arquivo de mídia não pode ser vazio.")
    if size_bytes <= 0:
        raise MediaValidationError("O arquivo de mídia não pode estar vazio (0 bytes).")

    if normalized_type == "image":
        if base_mime not in ALLOWED_IMAGE_MIMES:
            raise MediaValidationError(f"Formato de imagem não suportado: {base_mime}.")
        if size_bytes > MAX_IMAGE_BYTES:
            raise MediaValidationError("Imagem excede o limite máximo de 10 MB.")
        return normalized_type, base_mime

    if normalized_type == "audio":
        if base_mime not in ALLOWED_AUDIO_MIMES:
            raise MediaValidationError(f"Formato de áudio não suportado: {base_mime}.")
        if size_bytes > MAX_AUDIO_BYTES:
            raise MediaValidationError("Áudio excede o limite máximo de 20 MB.")
        return normalized_type, base_mime

    if normalized_type == "apkg":
        is_apkg_name = clean_name.lower().endswith(".apkg")
        if base_mime not in ALLOWED_APKG_MIMES and not is_apkg_name:
            raise MediaValidationError(f"Formato de pacote Anki inválido: {base_mime}.")
        if not is_apkg_name and base_mime == "application/octet-stream":
            raise MediaValidationError("Pacotes binários devem possuir extensão .apkg.")
        if size_bytes > MAX_APKG_BYTES:
            raise MediaValidationError("Pacote .apkg excede o limite máximo de 100 MB.")
        return normalized_type, base_mime

    raise MediaValidationError(
        f"Tipo de mídia '{media_type}' inválido. Use 'image', 'audio' ou 'apkg'."
    )


def build_user_media_key(user_id: UUID, media_type: str, mime_type: str) -> str:
    """Constrói chave isolada por usuário para armazenamento seguro no bucket/disco."""
    normalized_type = media_type.strip().lower()
    base_mime = normalize_mime_type(mime_type)
    ext = _MIME_TO_EXTENSION.get(base_mime)
    if ext is None:
        if normalized_type == "image":
            ext = ".png"
        elif normalized_type == "audio":
            ext = ".webm"
        else:
            ext = ".apkg"
    return f"users/{user_id}/{normalized_type}/{uuid4().hex}{ext}"


def validate_media_key_format(key: str) -> str:
    """Valida que a chave não contém Path Traversal, barras invertidas ou caracteres nulos."""
    cleaned = key.strip()
    if not cleaned:
        raise MediaValidationError("Chave de mídia vazia.")
    if "\x00" in cleaned or "\\" in cleaned or cleaned.startswith("/"):
        raise MediaValidationError("Chave de mídia contém caracteres de caminho inválidos.")
    segments = cleaned.split("/")
    if any(seg in ("", ".", "..") for seg in segments):
        raise MediaValidationError("Chave de mídia contém segmento inválido (Path Traversal).")
    return cleaned


def assert_media_key_ownership(key: str, user_id: UUID) -> str:
    """Garante formato seguro e pertencimento exclusivo da chave ao usuário autenticado."""
    cleaned = validate_media_key_format(key)
    expected_prefix = f"users/{user_id}/"
    if not cleaned.startswith(expected_prefix):
        raise ResourceOwnershipError(
            "Você não tem permissão para acessar ou referenciar esta mídia."
        )
    return cleaned


def build_local_media_get_url(key: str) -> str:
    """Monta URL relativa segura para servir mídia armazenada localmente."""
    return f"/api/v1/media/files/{quote(key, safe='/')}"


class IMediaStorage(Protocol):
    """Interface agnóstica de armazenamento de objetos para mídias de flashcards."""

    @property
    def backend_name(self) -> str:
        """Identificador do provedor ativo ('local' ou 'database')."""
        ...

    async def put_bytes(self, key: str, data: bytes, mime_type: str) -> str:
        """Grava bytes brutos sob a chave informada e retorna a própria chave."""
        ...

    async def get_bytes(self, key: str) -> bytes:
        """Lê os bytes do objeto armazenado sob a chave informada."""
        ...

    async def delete_object(self, key: str) -> None:
        """Remove o objeto armazenado de forma idempotente."""
        ...

    async def create_presigned_put_url(
        self,
        key: str,
        mime_type: str,
        expires_in: int = 300,
    ) -> str:
        """Gera URL pré-assinada (ou endpoint local) para upload HTTP PUT."""
        ...

    async def create_presigned_get_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        """Gera URL pré-assinada (ou endpoint local) para leitura HTTP GET."""
        ...
