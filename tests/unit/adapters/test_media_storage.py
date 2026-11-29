"""Testes unitários e de segurança para IMediaStorage (Disco Local e Banco Relacional)."""

from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from src.adapters.persistence.models import MediaObjectModel, UserModel
from src.adapters.persistence.repositories import SqlAlchemyUserRepository
from src.adapters.storage.media_storage import (
    DatabaseMediaStorageAdapter,
    LocalMediaStorageAdapter,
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
from src.infrastructure.database import Base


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
    Vulnerabilidade prevenida: IDOR em chaves de objeto e Path Traversal (../).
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
async def test_database_media_storage_adapter_crud_upsert_and_lgpd_cleanup() -> None:
    """Valida persistência, upsert, URLs, validação de chave e remoção LGPD em banco relacional."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with session_factory() as session:
        owner_id = uuid4()
        session.add(
            UserModel(
                id=owner_id,
                google_sub=f"sub-{owner_id.hex}",
                email="media@example.com",
                name="Media Tester",
            )
        )
        session.commit()

        storage = DatabaseMediaStorageAdapter(session=session)
        assert storage.backend_name == "database"

        key = f"users/{owner_id}/audio/rec.webm"
        put_url = await storage.create_presigned_put_url(key, "audio/webm;codecs=opus", 120)
        get_url = await storage.create_presigned_get_url(key, expires_in=600)
        assert put_url == f"/api/v1/media/upload?key={key}"
        assert get_url == f"/api/v1/media/files/{key}"

        assert await storage.put_bytes(key, b"AUDIO_V1", "audio/webm;codecs=opus") == key
        assert await storage.get_bytes(key) == b"AUDIO_V1"

        # Sobrescrita (upsert) na mesma chave atualiza payload e metadados
        await storage.put_bytes(key, b"AUDIO_V2_UPDATED", "audio/webm")
        assert await storage.get_bytes(key) == b"AUDIO_V2_UPDATED"
        row = session.get(MediaObjectModel, key)
        assert row is not None
        assert row.size_bytes == len(b"AUDIO_V2_UPDATED")
        assert row.owner_id == owner_id

        # Deleção e idempotência
        await storage.delete_object(key)
        await storage.delete_object(key)
        with pytest.raises(EntityNotFoundError):
            await storage.get_bytes(key)

        # Validação estrita de prefixo users/<uuid>/...
        with pytest.raises(MediaValidationError, match="users/<uuid>"):
            await storage.put_bytes("public/avatar.png", b"x", "image/png")
        with pytest.raises(MediaValidationError, match="users/<uuid>"):
            await storage.put_bytes("users/onlytwo", b"x", "image/png")
        with pytest.raises(MediaValidationError, match="Identificador de usuário inválido"):
            await storage.put_bytes("users/not-a-uuid/image/a.png", b"x", "image/png")

        # Limpeza explícita LGPD via SqlAlchemyUserRepository.delete
        second_key = f"users/{owner_id}/image/pic.png"
        await storage.put_bytes(second_key, b"PNG_BYTES", "image/png")
        assert session.get(MediaObjectModel, second_key) is not None

        user_repo = SqlAlchemyUserRepository(session)
        user_repo.delete(owner_id)
        session.commit()
        assert session.get(MediaObjectModel, second_key) is None


def test_get_media_storage_factory(tmp_path: Path) -> None:
    """Verifica fábrica get_media_storage alternando local, database e auto-detecção."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    session = sessionmaker(bind=engine)()
    try:
        with patch("src.adapters.storage.media_storage.settings") as mock_settings:
            mock_settings.LOCAL_MEDIA_DIR = str(tmp_path)

            mock_settings.MEDIA_STORAGE_BACKEND = "local"
            mock_settings.ENVIRONMENT = "production"
            assert isinstance(get_media_storage(db=session), LocalMediaStorageAdapter)

            mock_settings.MEDIA_STORAGE_BACKEND = "database"
            mock_settings.ENVIRONMENT = "development"
            adapter = get_media_storage(db=session)
            assert isinstance(adapter, DatabaseMediaStorageAdapter)
            assert adapter.backend_name == "database"

            mock_settings.MEDIA_STORAGE_BACKEND = ""
            mock_settings.ENVIRONMENT = "production"
            assert isinstance(get_media_storage(db=session), DatabaseMediaStorageAdapter)

            mock_settings.MEDIA_STORAGE_BACKEND = ""
            mock_settings.ENVIRONMENT = "development"
            assert isinstance(get_media_storage(db=session), LocalMediaStorageAdapter)
    finally:
        session.close()
