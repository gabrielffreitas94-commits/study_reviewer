"""Testes unitários e de segurança para IMediaStorage (Disco Local e Amazon S3 via moto)."""

from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from src.adapters.storage.media_storage import (
    LocalMediaStorageAdapter,
    S3MediaStorageAdapter,
    get_media_storage,
)
from src.application.ports.media_storage import (
    MAX_APKG_BYTES,
    assert_media_key_ownership,
    build_user_media_key,
    normalize_mime_type,
    validate_media_key_format,
    validate_media_payload,
)
from src.domain.exceptions import EntityNotFoundError, MediaValidationError, ResourceOwnershipError


def test_media_payload_validators_and_key_builder() -> None:
    """Valida normalização MIME, limites de tamanho e geração de chaves por tipo."""
    assert normalize_mime_type("Audio/WebM; codecs=opus") == "audio/webm"
    assert validate_media_payload("image", "image/png", 100, "img.png") == ("image", "image/png")
    assert validate_media_payload("audio", "audio/webm;codecs=opus", 500, "mic.webm") == (
        "audio",
        "audio/webm",
    )
    assert validate_media_payload("apkg", "application/zip", 1024, "deck.apkg") == (
        "apkg",
        "application/zip",
    )

    uid = uuid4()
    assert build_user_media_key(uid, "image", "image/png").endswith(".png")
    assert build_user_media_key(uid, "audio", "audio/unknown").endswith(".webm")
    assert build_user_media_key(uid, "apkg", "application/zip").endswith(".apkg")
    assert build_user_media_key(uid, "image", "image/custom").endswith(".png")

    with pytest.raises(MediaValidationError):
        validate_media_payload("image", "image/png", 100, "   ")
    with pytest.raises(MediaValidationError):
        validate_media_payload("image", "image/png", 0, "a.png")
    with pytest.raises(MediaValidationError):
        validate_media_payload("image", "text/plain", 100, "a.txt")
    with pytest.raises(MediaValidationError):
        validate_media_payload("image", "image/png", 11 * 1024 * 1024, "huge.png")
    with pytest.raises(MediaValidationError):
        validate_media_payload("audio", "audio/flac", 100, "a.flac")
    with pytest.raises(MediaValidationError):
        validate_media_payload("audio", "audio/mpeg", 21 * 1024 * 1024, "huge.mp3")
    with pytest.raises(MediaValidationError):
        validate_media_payload("apkg", "text/plain", 100, "bad.txt")
    with pytest.raises(MediaValidationError):
        validate_media_payload("apkg", "application/octet-stream", 100, "not_apkg.bin")
    with pytest.raises(MediaValidationError):
        validate_media_payload("apkg", "application/zip", MAX_APKG_BYTES + 1, "big.apkg")
    with pytest.raises(MediaValidationError):
        validate_media_payload("video", "video/mp4", 100, "v.mp4")


@pytest.mark.security
def test_media_key_ownership_blocks_idor_and_path_traversal() -> None:
    """
    Vulnerabilidade prevenida: IDOR em chaves de objeto S3/Disco e Path Traversal (../).
    Garantia de segurança: Chaves de outros usuários lançam ResourceOwnershipError e caminhos com
    '..', barras invertidas ou nulos são bloqueados com MediaValidationError antes de tocar I/O.
    """
    owner_a = uuid4()
    owner_b = uuid4()
    valid_key = f"users/{owner_a}/image/test.png"
    assert assert_media_key_ownership(valid_key, owner_a) == valid_key

    with pytest.raises(ResourceOwnershipError):
        assert_media_key_ownership(valid_key, owner_b)

    for bad_key in ("", "../secret.txt", "users\\a\\b.png", "/etc/passwd", "users/a/\x00.png"):
        with pytest.raises(MediaValidationError):
            validate_media_key_format(bad_key)


@pytest.mark.anyio
async def test_local_media_storage_crud_and_containment(tmp_path: Path) -> None:
    """Valida escrita, leitura, deleção idempotente e contenção em disco local."""
    storage = LocalMediaStorageAdapter(base_dir=tmp_path)
    assert storage.backend_name == "local"

    key = "users/111/image/pic.png"
    put_url = await storage.create_presigned_put_url(key, "image/png")
    get_url = await storage.create_presigned_get_url(key)
    assert "/api/v1/media/upload?key=" in put_url
    assert get_url == f"/api/v1/media/files/{key}"

    await storage.put_bytes(key, b"PNG_DATA", "image/png")
    assert await storage.get_bytes(key) == b"PNG_DATA"

    await storage.delete_object(key)
    await storage.delete_object(key)  # idempotente
    with pytest.raises(EntityNotFoundError):
        await storage.get_bytes(key)


@pytest.mark.security
@pytest.mark.anyio
async def test_local_media_storage_blocks_symlink_escape(tmp_path: Path) -> None:
    """
    Vulnerabilidade prevenida: Escapamento de diretório base via Path Traversal no adaptador local.
    Garantia de segurança: _resolve_safe_path valida prefixo canônico com is_relative_to e rejeita
    tentativas de saída ou resolução sobre o próprio diretório raiz.
    """
    storage = LocalMediaStorageAdapter(base_dir=tmp_path)
    outside = tmp_path.parent
    with pytest.raises(MediaValidationError):
        storage._resolve_safe_path("../outside.bin")
    with patch.object(Path, "resolve", return_value=outside):
        with pytest.raises(MediaValidationError, match="fora do diretório"):
            LocalMediaStorageAdapter._resolve_safe_path(storage, "users/a/b.png")


@pytest.mark.anyio
async def test_s3_media_storage_adapter_with_moto() -> None:
    """Testa operações completas no S3MediaStorageAdapter usando moto mock_aws."""
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="test-media-bucket")

        storage = S3MediaStorageAdapter(bucket_name="test-media-bucket", region_name="us-east-1")
        assert storage.backend_name == "s3"

        key = "users/u1/audio/rec.webm"
        await storage.put_bytes(key, b"AUDIO_BYTES", "audio/webm")
        assert await storage.get_bytes(key) == b"AUDIO_BYTES"

        put_url = await storage.create_presigned_put_url(key, "audio/webm", expires_in=120)
        get_url = await storage.create_presigned_get_url(key, expires_in=600)
        assert "test-media-bucket" in put_url
        assert "test-media-bucket" in get_url

        await storage.delete_object(key)
        with pytest.raises(EntityNotFoundError):
            await storage.get_bytes(key)

        with pytest.raises(MediaValidationError):
            S3MediaStorageAdapter(bucket_name="   ")

        # Erro S3 diferente de 404 deve ser relançado
        class _FailingClient:
            def get_object(self, **kwargs: object) -> object:
                raise ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")

        bad_storage = S3MediaStorageAdapter("b", "us-east-1", s3_client=_FailingClient())
        with pytest.raises(ClientError):
            await bad_storage.get_bytes("users/u1/audio/rec.webm")


def test_get_media_storage_factory(tmp_path: Path) -> None:
    """Verifica fábrica get_media_storage alternando local e s3."""
    with patch("src.adapters.storage.media_storage.settings") as mock_settings:
        mock_settings.MEDIA_STORAGE_BACKEND = "local"
        mock_settings.LOCAL_MEDIA_DIR = str(tmp_path)
        assert isinstance(get_media_storage(), LocalMediaStorageAdapter)

        mock_settings.MEDIA_STORAGE_BACKEND = "s3"
        mock_settings.MEDIA_S3_BUCKET = ""
        with pytest.raises(ValueError, match="MEDIA_S3_BUCKET"):
            get_media_storage()

        mock_settings.MEDIA_S3_BUCKET = "prod-bucket"
        mock_settings.effective_aws_region = "sa-east-1"
        with mock_aws():
            adapter = get_media_storage()
            assert isinstance(adapter, S3MediaStorageAdapter)
