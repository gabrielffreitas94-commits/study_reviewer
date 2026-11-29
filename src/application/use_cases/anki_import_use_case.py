"""Caso de uso para importação de pacotes Anki (.apkg) com segurança e mídias."""

import html
import io
import json
import re
import sqlite3
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote
from uuid import UUID

import zstandard as zstd

from src.application.dto.flashcard_dto import ApkgImportResultDTO
from src.application.ports.media_storage import (
    MAX_APKG_BYTES,
    IMediaStorage,
    build_user_media_key,
    validate_media_payload,
)
from src.application.ports.repositories import (
    IClockService,
    IDeckRepository,
    IFlashcardRepository,
)
from src.application.use_cases.deck_use_cases import ensure_deck_path
from src.application.use_cases.flashcard_use_cases import infer_mime_from_extension
from src.domain.entities import Deck, Flashcard, MediaItem
from src.domain.exceptions import DeckNotFoundError, MediaValidationError, ResourceOwnershipError

_MAX_UNCOMPRESSED_APKG_BYTES = 250 * 1024 * 1024  # 250 MB (proteção contra Zip Bomb)
_MAX_SQLITE_DB_BYTES = 180 * 1024 * 1024
_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"

_IMG_TAG_RE = re.compile(
    r"""<img\b[^>]*\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))[^>]*>""", re.IGNORECASE
)
_SOUND_TAG_RE = re.compile(r"\[sound:([^\]]+)\]", re.IGNORECASE)
_CLOZE_RE = re.compile(r"\{\{c\d+::(.*?)(?:::(.*?))?\}\}", re.DOTALL)
_BR_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_BLOCK_END_RE = re.compile(r"</(?:div|p|li|tr|h[1-6])>", re.IGNORECASE)
_ANY_TAG_RE = re.compile(r"<[^>]+>")


def _validate_zip_archive(data: bytes) -> zipfile.ZipFile:
    if not data:
        raise MediaValidationError("O pacote .apkg enviado está vazio.")
    if len(data) > MAX_APKG_BYTES:
        raise MediaValidationError("Pacote .apkg excede o limite máximo de 100 MB.")

    stream = io.BytesIO(data)
    if not zipfile.is_zipfile(stream):
        raise MediaValidationError("O arquivo enviado não é um pacote ZIP/.apkg válido.")

    stream.seek(0)
    zf = zipfile.ZipFile(stream, "r")
    total_uncompressed = 0
    for info in zf.infolist():
        member = info.filename
        if "\x00" in member or "\\" in member or member.startswith("/"):
            zf.close()
            raise MediaValidationError("Pacote .apkg rejeitado por conter caminhos inseguros.")
        if any(seg == ".." for seg in member.split("/")):
            zf.close()
            raise MediaValidationError(
                "Pacote .apkg rejeitado por tentativa de Zip-Slip (Path Traversal)."
            )
        total_uncompressed += max(0, info.file_size)
        if total_uncompressed > _MAX_UNCOMPRESSED_APKG_BYTES:
            zf.close()
            raise MediaValidationError(
                "Pacote .apkg excede o limite seguro de descompressão (Zip Bomb bloqueado)."
            )
    return zf


def _read_zip_member_bounded(zf: zipfile.ZipFile, member_name: str, max_bytes: int) -> bytes:
    with zf.open(member_name, "r") as handle:
        chunk = handle.read(max_bytes + 1)
    if len(chunk) > max_bytes:
        raise MediaValidationError("Entrada interna do pacote .apkg excede o limite de memória.")
    return chunk


def _decompress_zstd_bounded(raw: bytes, max_bytes: int) -> bytes:
    decompressor = zstd.ZstdDecompressor()
    with decompressor.stream_reader(io.BytesIO(raw)) as reader:
        chunks: list[bytes] = []
        total = 0
        while True:
            part = reader.read(65536)
            if not part:
                break
            total += len(part)
            if total > max_bytes:
                raise MediaValidationError(
                    "Dados zstd descomprimidos do pacote .apkg excedem o limite seguro."
                )
            chunks.append(part)
    return b"".join(chunks)


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while pos < len(buf):
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, pos
        shift += 7
        if shift > 63:
            raise ValueError("Varint malformado no manifesto de mídia.")
    raise ValueError("Varint truncado no manifesto de mídia.")


def _parse_media_entry_name(entry_bytes: bytes) -> str:
    pos = 0
    while pos < len(entry_bytes):
        tag, pos = _read_varint(entry_bytes, pos)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if wire_type == 2:
            length, pos = _read_varint(entry_bytes, pos)
            payload = entry_bytes[pos : pos + length]
            pos += length
            if field_num == 1:
                return payload.decode("utf-8", errors="replace")
        elif wire_type == 0:
            _, pos = _read_varint(entry_bytes, pos)
        elif wire_type == 1:
            pos += 8
        elif wire_type == 5:
            pos += 4
        else:
            break
    return ""


def _parse_media_protobuf(buf: bytes) -> dict[str, str]:
    mapping: dict[str, str] = {}
    pos = 0
    idx = 0
    try:
        while pos < len(buf):
            tag, pos = _read_varint(buf, pos)
            field_num = tag >> 3
            wire_type = tag & 0x07
            if wire_type == 2:
                length, pos = _read_varint(buf, pos)
                payload = buf[pos : pos + length]
                pos += length
                if field_num == 1:
                    name = _parse_media_entry_name(payload)
                    if name:
                        mapping[str(idx)] = name
                    idx += 1
            elif wire_type == 0:
                _, pos = _read_varint(buf, pos)
            elif wire_type == 1:
                pos += 8
            elif wire_type == 5:
                pos += 4
            else:
                break
    except Exception:
        return {}
    return mapping


def _parse_media_manifest(zf: zipfile.ZipFile) -> dict[str, str]:
    names = set(zf.namelist())
    if "media" not in names:
        return {}
    raw = _read_zip_member_bounded(zf, "media", 50 * 1024 * 1024)
    if not raw:
        return {}
    if raw.startswith(_ZSTD_MAGIC):
        raw = _decompress_zstd_bounded(raw, 50 * 1024 * 1024)
    try:
        loaded = json.loads(raw.decode("utf-8"))
        if isinstance(loaded, dict):
            return {str(k): str(v) for k, v in loaded.items() if isinstance(v, str)}
    except (UnicodeDecodeError, json.JSONDecodeError):
        pass
    return _parse_media_protobuf(raw)


def _extract_sqlite_collection(zf: zipfile.ZipFile) -> bytes:
    members = set(zf.namelist())
    if "collection.anki21b" in members:
        raw = _read_zip_member_bounded(zf, "collection.anki21b", MAX_APKG_BYTES)
        return _decompress_zstd_bounded(raw, _MAX_SQLITE_DB_BYTES)
    if "collection.anki21" in members:
        return _read_zip_member_bounded(zf, "collection.anki21", _MAX_SQLITE_DB_BYTES)
    if "collection.anki2" in members:
        return _read_zip_member_bounded(zf, "collection.anki2", _MAX_SQLITE_DB_BYTES)
    raise MediaValidationError(
        "Pacote .apkg não contém collection.anki21b, collection.anki21 ou collection.anki2."
    )


def _extract_deck_names(conn: sqlite3.Connection) -> dict[int, str]:
    deck_names: dict[int, str] = {}
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    if "decks" in tables:
        for did, name in conn.execute("SELECT id, name FROM decks").fetchall():
            clean = str(name).replace("\x1f", "::").strip()
            if clean:
                deck_names[int(did)] = clean
        if deck_names:
            return deck_names

    if "col" in tables:
        row = conn.execute("SELECT decks FROM col LIMIT 1").fetchone()
        if row and row[0]:
            raw_decks = json.loads(str(row[0]))
            if isinstance(raw_decks, dict):
                for did_str, info in raw_decks.items():
                    if isinstance(info, dict) and info.get("name"):
                        deck_names[int(did_str)] = str(info["name"]).replace("\x1f", "::").strip()
    return deck_names


def _extract_media_refs(html_fragment: str) -> list[str]:
    refs: list[str] = []
    for match in _IMG_TAG_RE.finditer(html_fragment):
        raw_src = match.group(1) or match.group(2) or match.group(3) or ""
        if raw_src and not raw_src.lower().startswith(("http://", "https://", "data:")):
            refs.append(unquote(raw_src).strip())
    for match in _SOUND_TAG_RE.finditer(html_fragment):
        sound_ref = match.group(1).strip()
        if sound_ref:
            refs.append(unquote(sound_ref))
    return refs


def _html_to_clean_markdown(raw: str, cloze_mode: str | None = None) -> str:
    text = _IMG_TAG_RE.sub("", raw)
    text = _SOUND_TAG_RE.sub("", text)
    if cloze_mode == "front":
        text = _CLOZE_RE.sub(
            lambda m: f"[{m.group(2).strip()}]" if m.group(2) else "[...]",
            text,
        )
    elif cloze_mode == "back":
        text = _CLOZE_RE.sub(lambda m: f"**{m.group(1).strip()}**", text)
    text = _BR_TAG_RE.sub("\n", text)
    text = _BLOCK_END_RE.sub("\n", text)
    text = re.sub(r"</?(?:b|strong)\b[^>]*>", "**", text, flags=re.IGNORECASE)
    text = re.sub(r"</?(?:i|em)\b[^>]*>", "*", text, flags=re.IGNORECASE)
    text = _ANY_TAG_RE.sub("", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = [line.strip() for line in text.splitlines()]
    compact = "\n".join(line for line in lines if line)
    return compact.strip()


class ImportAnkiPackageUseCase:
    """Importa pacotes .apkg (Anki legado e zstd anki21b) para Baralhos e Flashcards."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        media_storage: IMediaStorage,
        clock_service: IClockService | None = None,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._media_storage = media_storage
        self._clock = clock_service

    async def execute(
        self,
        user_id: UUID,
        filename: str,
        data: bytes,
        target_parent_deck_id: UUID | None = None,
    ) -> ApkgImportResultDTO:
        """Valida .apkg contra Zip-Slip/Zip-Bomb, extrai mídias, cria baralhos e salva cartões."""
        if target_parent_deck_id is not None:
            parent_deck = self._deck_repo.get_by_id(target_parent_deck_id)
            if parent_deck is None:
                raise DeckNotFoundError("Baralho pai de destino não encontrado.")
            if parent_deck.owner_id != user_id:
                raise ResourceOwnershipError("Sem permissão para importar para este baralho.")

        zf = _validate_zip_archive(data)
        try:
            sqlite_bytes = _extract_sqlite_collection(zf)
            media_index_to_name = _parse_media_manifest(zf)
            name_to_zip_member = {
                original_name: idx_key for idx_key, original_name in media_index_to_name.items()
            }
            zip_names = set(zf.namelist())
            for idx_key, orig_name in media_index_to_name.items():
                if orig_name in zip_names and idx_key not in zip_names:
                    name_to_zip_member[orig_name] = orig_name

            with tempfile.TemporaryDirectory() as tmp_dir:
                db_path = Path(tmp_dir) / "collection.sqlite"
                db_path.write_bytes(sqlite_bytes)
                conn = sqlite3.connect(str(db_path))
                try:
                    deck_names = _extract_deck_names(conn)
                    rows = conn.execute(
                        """
                        SELECT c.did, n.flds, n.tags
                        FROM cards c
                        JOIN notes n ON c.nid = n.id
                        ORDER BY c.id ASC
                        """
                    ).fetchall()
                finally:
                    conn.close()

            now = self._clock.now() if self._clock is not None else datetime.now(UTC)
            default_deck_name = Path(filename).stem or "Baralho Importado Anki"
            decks_by_path: dict[str, Deck] = {}
            decks_created = 0
            uploaded_cache: dict[str, MediaItem] = {}
            warnings: list[str] = []
            cards_to_save: list[Flashcard] = []
            skipped = 0

            for did, raw_flds, raw_tags in rows:
                deck_path = deck_names.get(int(did), default_deck_name)
                if deck_path.lower() == "default" and len(deck_names) == 1:
                    deck_path = default_deck_name

                if deck_path not in decks_by_path:
                    deck_entity, created = ensure_deck_path(
                        deck_repo=self._deck_repo,
                        owner_id=user_id,
                        deck_path=deck_path,
                        root_parent_id=target_parent_deck_id,
                    )
                    decks_by_path[deck_path] = deck_entity
                    if created:
                        decks_created += 1

                target_deck = decks_by_path[deck_path]
                fields = str(raw_flds).split("\x1f")
                raw_front = fields[0] if fields else ""
                has_cloze = bool(_CLOZE_RE.search(raw_front)) and len(fields) == 1
                raw_back = (
                    raw_front
                    if has_cloze
                    else "\n\n".join(part for part in fields[1:] if part.strip())
                )

                front_media = await self._upload_refs(
                    zf=zf,
                    zip_names=zip_names,
                    name_to_member=name_to_zip_member,
                    refs=_extract_media_refs(raw_front),
                    user_id=user_id,
                    cache=uploaded_cache,
                    warnings=warnings,
                )
                back_media = await self._upload_refs(
                    zf=zf,
                    zip_names=zip_names,
                    name_to_member=name_to_zip_member,
                    refs=[] if has_cloze else _extract_media_refs(raw_back),
                    user_id=user_id,
                    cache=uploaded_cache,
                    warnings=warnings,
                )

                front_text = _html_to_clean_markdown(
                    raw_front, cloze_mode="front" if has_cloze else None
                )
                back_text = _html_to_clean_markdown(
                    raw_back, cloze_mode="back" if has_cloze else None
                )
                if (not front_text and not front_media) or (not back_text and not back_media):
                    skipped += 1
                    continue

                tags = tuple(t.strip() for t in str(raw_tags or "").split() if t.strip())
                cards_to_save.append(
                    Flashcard(
                        deck_id=target_deck.id,
                        owner_id=user_id,
                        front_text=front_text,
                        back_text=back_text,
                        front_media=front_media,
                        back_media=back_media,
                        tags=tags,
                        due_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )

            if cards_to_save:
                self._flashcard_repo.save_all(cards_to_save)

            first_deck = next(iter(decks_by_path.values()), None)
            return ApkgImportResultDTO(
                package_filename=filename,
                decks_created=decks_created,
                cards_imported=len(cards_to_save),
                cards_skipped=skipped,
                media_uploaded=len(uploaded_cache),
                root_deck_id=first_deck.id if first_deck is not None else target_parent_deck_id,
                warnings=warnings[:20],
            )
        finally:
            zf.close()

    async def _upload_refs(
        self,
        zf: zipfile.ZipFile,
        zip_names: set[str],
        name_to_member: dict[str, str],
        refs: list[str],
        user_id: UUID,
        cache: dict[str, MediaItem],
        warnings: list[str],
    ) -> tuple[MediaItem, ...]:
        items: list[MediaItem] = []
        for ref in refs:
            if ref in cache:
                items.append(cache[ref])
                continue
            member_name = name_to_member.get(ref)
            if member_name is None and ref in zip_names:
                member_name = ref
            if member_name is None or member_name not in zip_names:
                warnings.append(f"Mídia referenciada '{ref}' ausente no pacote.")
                continue

            mime = infer_mime_from_extension(ref)
            if mime is None:
                warnings.append(f"Formato de mídia ignorado: '{ref}'.")
                continue

            media_type = "image" if mime.startswith("image/") else "audio"
            max_limit = 10 * 1024 * 1024 if media_type == "image" else 20 * 1024 * 1024
            try:
                raw_bytes = _read_zip_member_bounded(zf, member_name, max_limit)
                norm_type, base_mime = validate_media_payload(
                    media_type=media_type,
                    mime_type=mime,
                    size_bytes=len(raw_bytes),
                    filename=ref,
                )
                key = build_user_media_key(
                    user_id=user_id, media_type=norm_type, mime_type=base_mime
                )
                await self._media_storage.put_bytes(key, raw_bytes, base_mime)
                item = MediaItem(
                    key=key,
                    media_type=norm_type,
                    mime_type=base_mime,
                    filename=ref[:120],
                    size_bytes=len(raw_bytes),
                )
                cache[ref] = item
                items.append(item)
            except MediaValidationError as exc:
                warnings.append(f"Mídia '{ref}' ignorada: {exc}")
        return tuple(items)
