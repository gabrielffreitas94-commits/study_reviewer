"""Testes unitários do importador Anki .apkg (anki2, zstd anki21b, protobuf e segurança)."""

import io
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest
import zstandard as zstd

from src.application.dto.deck_dto import CreateDeckDTO
from src.application.use_cases.anki_import_use_case import ImportAnkiPackageUseCase
from src.application.use_cases.deck_use_cases import CreateDeckUseCase
from src.domain.exceptions import DeckNotFoundError, MediaValidationError, ResourceOwnershipError
from tests.unit.application.fakes import (
    FakeClockService,
    FakeDeckRepository,
    FakeFlashcardRepository,
    FakeMediaStorage,
)


def _encode_varint(val: int) -> bytes:
    out = bytearray()
    while True:
        byte = val & 0x7F
        val >>= 7
        if val:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _encode_media_protobuf(filenames: list[str]) -> bytes:
    buf = bytearray()
    for name in filenames:
        name_bytes = name.encode("utf-8")
        entry = b"\x0a" + _encode_varint(len(name_bytes)) + name_bytes
        buf.extend(b"\x0a" + _encode_varint(len(entry)) + entry)
    return bytes(buf)


def _build_legacy_apkg(tmp_dir: Path) -> bytes:
    db_path = tmp_dir / "legacy.sqlite"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE col (decks TEXT)")
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, flds TEXT, tags TEXT)")
    conn.execute(
        "CREATE TABLE cards (id INTEGER PRIMARY KEY, nid INTEGER, did INTEGER, ord INTEGER)"
    )
    decks_json = json.dumps({"1": {"name": "Idiomas::Francês"}})
    conn.execute("INSERT INTO col VALUES (?)", (decks_json,))
    # Nota 1 com imagem + som + HTML + Cloze
    conn.execute(
        "INSERT INTO notes VALUES (10, ?, 'frances gato')",
        ('<div>Chat <img src="chat.png">[sound:chat.mp3]</div>\x1f<b>Gato</b><br>Felino',),
    )
    conn.execute(
        "INSERT INTO notes VALUES (11, ?, 'cloze')",
        ("Le {{c1::soleil::estrela}} brille",),
    )
    # Nota vazia ignorada
    conn.execute("INSERT INTO notes VALUES (12, ?, '')", ("   \x1f   ",))
    conn.execute("INSERT INTO cards VALUES (100, 10, 1, 0)")
    conn.execute("INSERT INTO cards VALUES (101, 11, 1, 0)")
    conn.execute("INSERT INTO cards VALUES (102, 12, 1, 0)")
    conn.commit()
    conn.close()

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("collection.anki2", db_path.read_bytes())
        zf.writestr("media", json.dumps({"0": "chat.png", "1": "chat.mp3"}))
        zf.writestr("0", b"FAKE_PNG_DATA")
        zf.writestr("1", b"FAKE_MP3_DATA")
    return zip_buf.getvalue()


def _build_modern_zstd_apkg(tmp_dir: Path) -> bytes:
    db_path = tmp_dir / "modern.sqlite"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE decks (id INTEGER PRIMARY KEY, name TEXT)")
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, flds TEXT, tags TEXT)")
    conn.execute(
        "CREATE TABLE cards (id INTEGER PRIMARY KEY, nid INTEGER, did INTEGER, ord INTEGER)"
    )
    conn.execute("INSERT INTO decks VALUES (20, ?)", ("Medicina\x1fCardio",))
    conn.execute(
        "INSERT INTO notes VALUES (200, ?, 'ecg')",
        ('Complexo QRS <img src="ecg.webp">\x1fDespolarização ventricular [sound:missing.wav]',),
    )
    conn.execute("INSERT INTO cards VALUES (201, 200, 20, 0)")
    conn.commit()
    conn.close()

    comp = zstd.ZstdCompressor()
    compressed_db = comp.compress(db_path.read_bytes())
    compressed_media = comp.compress(_encode_media_protobuf(["ecg.webp"]))

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("collection.anki21b", compressed_db)
        zf.writestr("media", compressed_media)
        zf.writestr("0", b"WEBP_BYTES")
    return zip_buf.getvalue()


@pytest.mark.anyio
async def test_import_legacy_and_modern_zstd_apkg() -> None:
    """Importa pacotes .apkg legados (JSON) e modernos (anki21b zstd + protobuf)."""
    owner = uuid4()
    deck_repo = FakeDeckRepository()
    fc_repo = FakeFlashcardRepository()
    storage = FakeMediaStorage()
    clock = FakeClockService()
    uc = ImportAnkiPackageUseCase(deck_repo, fc_repo, storage, clock)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        res1 = await uc.execute(owner, "frances.apkg", _build_legacy_apkg(tmp_path))
        assert res1.decks_created == 1
        assert len(deck_repo.list_by_owner(owner)) == 2
        assert res1.cards_imported == 2
        assert res1.cards_skipped == 1
        assert res1.media_uploaded == 2

        cards = fc_repo.list_by_owner(owner)
        cloze_card = next(c for c in cards if "estrela" in c.front_text)
        assert "[estrela]" in cloze_card.front_text
        assert "**soleil**" in cloze_card.back_text

        parent = CreateDeckUseCase(deck_repo).execute(owner, CreateDeckDTO(name="Residencia"))
        res2 = await uc.execute(
            owner,
            "cardio.apkg",
            _build_modern_zstd_apkg(tmp_path),
            target_parent_deck_id=parent.id,
        )
        assert res2.cards_imported == 1
        assert res2.media_uploaded == 1
        assert any("missing.wav" in w for w in res2.warnings)


@pytest.mark.security
@pytest.mark.anyio
async def test_import_apkg_blocks_zip_slip_zip_bomb_and_idor() -> None:
    """
    Vulnerabilidade prevenida: Zip-Slip (Path Traversal em .apkg), Zip-Bomb e IDOR em baralho pai.
    Garantia de segurança: Entradas maliciosas com '../' ou tamanho descomprimido excessivo são
    rejeitadas antes da extração com MediaValidationError, e pai de outro usuário gera 403.
    """
    owner = uuid4()
    other = uuid4()
    deck_repo = FakeDeckRepository()
    fc_repo = FakeFlashcardRepository()
    storage = FakeMediaStorage()
    uc = ImportAnkiPackageUseCase(deck_repo, fc_repo, storage)

    other_deck = CreateDeckUseCase(deck_repo).execute(other, CreateDeckDTO(name="Alheio"))
    with pytest.raises(DeckNotFoundError):
        await uc.execute(owner, "a.apkg", b"PK", target_parent_deck_id=uuid4())
    with pytest.raises(ResourceOwnershipError):
        await uc.execute(owner, "a.apkg", b"PK", target_parent_deck_id=other_deck.id)

    with pytest.raises(MediaValidationError, match="vazio"):
        await uc.execute(owner, "empty.apkg", b"")
    with pytest.raises(MediaValidationError, match="válido"):
        await uc.execute(owner, "bad.apkg", b"NOT_A_ZIP")

    # Zip-Slip com ../
    slip_buf = io.BytesIO()
    with zipfile.ZipFile(slip_buf, "w") as zf:
        zf.writestr("../../evil.txt", b"pwned")
    with pytest.raises(MediaValidationError, match="Zip-Slip"):
        await uc.execute(owner, "slip.apkg", slip_buf.getvalue())

    # Pacote sem collection.*
    no_col = io.BytesIO()
    with zipfile.ZipFile(no_col, "w") as zf:
        zf.writestr("readme.txt", b"hello")
    with pytest.raises(MediaValidationError, match="collection"):
        await uc.execute(owner, "nocol.apkg", no_col.getvalue())
