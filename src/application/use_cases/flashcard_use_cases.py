"""Casos de uso de Flashcards estilo Anki FSRS-4.5 e Mídias (Clean Architecture - Camada 2)."""

import csv
import io
from datetime import UTC, datetime, timedelta
from uuid import UUID

from src.application.dto.flashcard_dto import (
    BatchCreateFlashcardsDTO,
    CreateFlashcardDTO,
    FlashcardDTO,
    MediaItemInputDTO,
    MediaItemOutputDTO,
    NextDueFlashcardDTO,
    ReviewFlashcardInputDTO,
    ReviewFlashcardResultDTO,
    StudyQueueCountsDTO,
    UndoFlashcardReviewResultDTO,
    UpdateFlashcardDTO,
)
from src.application.ports.media_storage import (
    IMediaStorage,
    PresignedUploadSpec,
    assert_media_key_ownership,
    build_local_media_get_url,
    build_user_media_key,
    normalize_mime_type,
    validate_media_payload,
)
from src.application.ports.repositories import (
    IClockService,
    IDeckRepository,
    IFlashcardRepository,
    IReviewAuditRepository,
)
from src.domain.entities import Deck, Flashcard, MediaItem, ReviewAuditLog
from src.domain.exceptions import (
    DeckNotFoundError,
    DomainValidationError,
    FlashcardNotFoundError,
    MediaValidationError,
    NoReviewToUndoError,
    ResourceOwnershipError,
)
from src.domain.fsrs import FSRSSchedulerService, FSRSState

_LEARN_AHEAD_WINDOW = timedelta(minutes=20)
_EXT_TO_MIME: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".webm": "audio/webm",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
}


def _now_utc(clock: IClockService | None) -> datetime:
    return clock.now() if clock is not None else datetime.now(UTC)


def _deck_full_names(decks: list[Deck]) -> dict[UUID, str]:
    by_id = {d.id: d for d in decks}
    memo: dict[UUID, str] = {}

    def _resolve(did: UUID, seen: set[UUID]) -> str:
        if did in memo:
            return memo[did]
        deck = by_id[did]
        if deck.parent_id is None or deck.parent_id not in by_id or deck.parent_id in seen:
            memo[did] = deck.name
            return deck.name
        seen.add(did)
        full = f"{_resolve(deck.parent_id, seen)}::{deck.name}"
        memo[did] = full
        return full

    for d in decks:
        _resolve(d.id, set())
    return memo


def _validate_media_inputs(
    items: list[MediaItemInputDTO],
    user_id: UUID,
) -> tuple[MediaItem, ...]:
    validated: list[MediaItem] = []
    for item in items:
        clean_key = assert_media_key_ownership(item.key, user_id)
        norm_type, base_mime = validate_media_payload(
            media_type=item.media_type,
            mime_type=item.mime_type,
            size_bytes=item.size_bytes,
            filename=item.filename,
        )
        validated.append(
            MediaItem(
                key=clean_key,
                media_type=norm_type,
                mime_type=base_mime,
                filename=item.filename,
                size_bytes=item.size_bytes,
            )
        )
    return tuple(validated)


async def _sign_media_tuple(
    items: tuple[MediaItem, ...],
    media_storage: IMediaStorage | None,
) -> list[MediaItemOutputDTO]:
    outputs: list[MediaItemOutputDTO] = []
    for item in items:
        if media_storage is not None:
            url = await media_storage.create_presigned_get_url(item.key)
        else:
            url = build_local_media_get_url(item.key)
        outputs.append(
            MediaItemOutputDTO(
                key=item.key,
                media_type=item.media_type,
                mime_type=item.mime_type,
                filename=item.filename,
                size_bytes=item.size_bytes,
                url=url,
            )
        )
    return outputs


async def _to_flashcard_dto(
    card: Flashcard,
    deck_name: str,
    media_storage: IMediaStorage | None,
) -> FlashcardDTO:
    front_media = await _sign_media_tuple(card.front_media, media_storage)
    back_media = await _sign_media_tuple(card.back_media, media_storage)
    return FlashcardDTO(
        id=card.id,
        deck_id=card.deck_id,
        deck_name=deck_name,
        owner_id=card.owner_id,
        front_text=card.front_text,
        back_text=card.back_text,
        front_media=front_media,
        back_media=back_media,
        tags=list(card.tags),
        autoplay_audio=card.autoplay_audio,
        is_suspended=card.is_suspended,
        state=card.state,
        stability=card.stability,
        difficulty=card.difficulty,
        due_at=card.due_at,
        last_reviewed_at=card.last_reviewed_at,
        reps=card.reps,
        lapses=card.lapses,
        step_index=card.step_index,
        mastery_level=card.mastery_level,
        created_at=card.created_at,
        updated_at=card.updated_at,
    )


class RequestMediaUploadUseCase:
    """Valida metadados e gera chave + URL pré-assinada para upload de imagem ou áudio."""

    def __init__(self, media_storage: IMediaStorage) -> None:
        self._media_storage = media_storage

    async def execute(
        self,
        user_id: UUID,
        media_type: str,
        mime_type: str,
        filename: str,
        size_bytes: int,
    ) -> PresignedUploadSpec:
        """Gera URL PUT pré-assinada (S3) ou endpoint local para gravação/anexo."""
        norm_type, base_mime = validate_media_payload(
            media_type=media_type,
            mime_type=mime_type,
            size_bytes=size_bytes,
            filename=filename,
        )
        key = build_user_media_key(user_id=user_id, media_type=norm_type, mime_type=base_mime)
        upload_url = await self._media_storage.create_presigned_put_url(
            key=key,
            mime_type=base_mime,
            expires_in=300,
        )
        preview_url = await self._media_storage.create_presigned_get_url(key=key, expires_in=3600)
        return PresignedUploadSpec(
            key=key,
            upload_url=upload_url,
            method="PUT",
            content_type=base_mime,
            preview_url=preview_url,
            expires_in=300,
        )


class UploadMediaBytesUseCase:
    """Persiste bytes de mídia diretamente (modo local ou fallback multipart)."""

    def __init__(self, media_storage: IMediaStorage) -> None:
        self._media_storage = media_storage

    async def execute(
        self,
        user_id: UUID,
        key: str,
        data: bytes,
        mime_type: str,
    ) -> str:
        """Valida posse da chave, MIME e limite de tamanho antes de persistir."""
        clean_key = assert_media_key_ownership(key, user_id)
        parts = clean_key.split("/")
        if len(parts) < 4:
            raise MediaValidationError("Estrutura de chave de mídia inválida.")
        media_type = parts[2]
        filename = parts[-1]
        _, base_mime = validate_media_payload(
            media_type=media_type,
            mime_type=mime_type,
            size_bytes=len(data),
            filename=filename,
        )
        await self._media_storage.put_bytes(clean_key, data, base_mime)
        return await self._media_storage.create_presigned_get_url(clean_key, expires_in=3600)


class GetMediaBytesUseCase:
    """Lê bytes de mídia garantindo isolamento exclusivo ao usuário proprietário."""

    def __init__(self, media_storage: IMediaStorage) -> None:
        self._media_storage = media_storage

    async def execute(self, user_id: UUID, key: str) -> tuple[bytes, str]:
        """Retorna tupla (bytes, content_type) após checar posse da chave."""
        clean_key = assert_media_key_ownership(key, user_id)
        data = await self._media_storage.get_bytes(clean_key)
        lower_key = clean_key.lower()
        content_type = "application/octet-stream"
        for ext, mime in _EXT_TO_MIME.items():
            if lower_key.endswith(ext):
                content_type = mime
                break
        return data, content_type


class CreateFlashcardUseCase:
    """Cria um novo Flashcard Frente/Verso (com Markdown e Mídias) em um baralho."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        clock_service: IClockService | None = None,
        media_storage: IMediaStorage | None = None,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._clock = clock_service
        self._media_storage = media_storage

    async def execute(self, user_id: UUID, input_dto: CreateFlashcardDTO) -> FlashcardDTO:
        """Valida posse do baralho e chaves de mídia antes de persistir o cartão."""
        deck = self._deck_repo.get_by_id(input_dto.deck_id)
        if deck is None:
            raise DeckNotFoundError("Baralho não encontrado.")
        if deck.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para adicionar neste baralho.")

        now = _now_utc(self._clock)
        front_media = _validate_media_inputs(input_dto.front_media, user_id)
        back_media = _validate_media_inputs(input_dto.back_media, user_id)
        card = Flashcard(
            deck_id=deck.id,
            owner_id=user_id,
            front_text=input_dto.front_text,
            back_text=input_dto.back_text,
            front_media=front_media,
            back_media=back_media,
            tags=tuple(t.strip() for t in input_dto.tags if t.strip()),
            autoplay_audio=input_dto.autoplay_audio,
            due_at=now,
            created_at=now,
            updated_at=now,
        )
        saved = self._flashcard_repo.save(card)
        return await _to_flashcard_dto(saved, deck.name, self._media_storage)


class BatchCreateFlashcardsUseCase:
    """Cria múltiplos Flashcards em lote a partir de lista JSON ou CSV/TSV."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        clock_service: IClockService | None = None,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._clock = clock_service

    def execute(self, user_id: UUID, input_dto: BatchCreateFlashcardsDTO) -> list[UUID]:
        """Valida itens/CSV e persiste todos os cartões atomicamente no baralho."""
        deck = self._deck_repo.get_by_id(input_dto.deck_id)
        if deck is None:
            raise DeckNotFoundError("Baralho não encontrado.")
        if deck.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para criar cartões em lote neste baralho.")

        pairs: list[tuple[str, str, list[str]]] = [
            (item.front_text, item.back_text, item.tags) for item in input_dto.items
        ]
        if input_dto.csv_text and input_dto.csv_text.strip():
            pairs.extend(self._parse_delimited_text(input_dto.csv_text))

        if not pairs:
            raise DomainValidationError("Nenhum cartão válido encontrado para criação em lote.")
        if len(pairs) > 1000:
            raise DomainValidationError("Máximo de 1000 cartões por importação em lote.")

        now = _now_utc(self._clock)
        cards = [
            Flashcard(
                deck_id=deck.id,
                owner_id=user_id,
                front_text=front,
                back_text=back,
                tags=tuple(t.strip() for t in tags if t.strip()),
                due_at=now,
                created_at=now,
                updated_at=now,
            )
            for front, back, tags in pairs
        ]
        saved = self._flashcard_repo.save_all(cards)
        return [c.id for c in saved]

    @staticmethod
    def _parse_delimited_text(raw_text: str) -> list[tuple[str, str, list[str]]]:
        lines = raw_text.splitlines()
        delimiter: str | None = None
        data_lines: list[str] = []

        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#separator:"):
                delimiter_name = stripped.split(":", 1)[1].strip().lower()
                if delimiter_name == "tab":
                    delimiter = "\t"
                elif delimiter_name in ("semicolon", ";"):
                    delimiter = ";"
                elif delimiter_name in ("comma", ","):
                    delimiter = ","
                continue
            if stripped.startswith("#"):
                continue
            data_lines.append(line)

        if not data_lines:
            return []

        if delimiter is None:
            sample = "\n".join(data_lines[:5])
            if "\t" in sample:
                delimiter = "\t"
            elif ";" in sample:
                delimiter = ";"
            else:
                delimiter = ","

        reader = csv.reader(io.StringIO("\n".join(data_lines)), delimiter=delimiter)
        parsed: list[tuple[str, str, list[str]]] = []
        for idx, row in enumerate(reader):
            if len(row) < 2:
                continue
            front = row[0].strip()
            back = row[1].strip()
            if (
                idx == 0
                and front.lower() in {"front", "frente", "pergunta"}
                and back.lower()
                in {
                    "back",
                    "verso",
                    "resposta",
                }
            ):
                continue
            if not front or not back:
                continue
            tags = (
                [t.strip() for t in row[2].replace(",", " ").split() if t.strip()]
                if len(row) > 2
                else []
            )
            parsed.append((front, back, tags))
        return parsed


class UpdateFlashcardUseCase:
    """Atualiza conteúdo, mídias, tags, baralho ou suspensão de um Flashcard."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        clock_service: IClockService | None = None,
        media_storage: IMediaStorage | None = None,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._clock = clock_service
        self._media_storage = media_storage

    async def execute(
        self,
        user_id: UUID,
        flashcard_id: UUID,
        input_dto: UpdateFlashcardDTO,
    ) -> FlashcardDTO:
        """Valida propriedade do cartão e eventual baralho de destino."""
        card = self._flashcard_repo.get_by_id(flashcard_id)
        if card is None:
            raise FlashcardNotFoundError("Flashcard não encontrado.")
        if card.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para editar este flashcard.")

        target_deck_id = card.deck_id
        if input_dto.deck_id is not None and input_dto.deck_id != card.deck_id:
            target_deck = self._deck_repo.get_by_id(input_dto.deck_id)
            if target_deck is None:
                raise DeckNotFoundError("Baralho de destino não encontrado.")
            if target_deck.owner_id != user_id:
                raise ResourceOwnershipError("Sem permissão para mover cartão para este baralho.")
            target_deck_id = target_deck.id

        front_media = (
            _validate_media_inputs(input_dto.front_media, user_id)
            if input_dto.front_media is not None
            else card.front_media
        )
        back_media = (
            _validate_media_inputs(input_dto.back_media, user_id)
            if input_dto.back_media is not None
            else card.back_media
        )
        tags = (
            tuple(t.strip() for t in input_dto.tags if t.strip())
            if input_dto.tags is not None
            else card.tags
        )
        autoplay = (
            input_dto.autoplay_audio
            if input_dto.autoplay_audio is not None
            else card.autoplay_audio
        )

        card.deck_id = target_deck_id
        card.update_content(
            front_text=input_dto.front_text,
            back_text=input_dto.back_text,
            front_media=front_media,
            back_media=back_media,
            tags=tags,
            autoplay_audio=autoplay,
        )
        if input_dto.is_suspended is not None:
            card.is_suspended = input_dto.is_suspended
        card.updated_at = _now_utc(self._clock)

        saved = self._flashcard_repo.save(card)
        deck = self._deck_repo.get_by_id(saved.deck_id)
        deck_name = deck.name if deck is not None else ""
        return await _to_flashcard_dto(saved, deck_name, self._media_storage)


class ToggleSuspendFlashcardUseCase:
    """Alterna o estado de suspensão estilo Anki (@) sem apagar o histórico FSRS."""

    def __init__(self, flashcard_repo: IFlashcardRepository) -> None:
        self._flashcard_repo = flashcard_repo

    def execute(
        self,
        user_id: UUID,
        flashcard_id: UUID,
        suspended: bool | None = None,
    ) -> Flashcard:
        """Suspende ou reativa o flashcard após checar propriedade."""
        card = self._flashcard_repo.get_by_id(flashcard_id)
        if card is None:
            raise FlashcardNotFoundError("Flashcard não encontrado.")
        if card.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para suspender este flashcard.")

        card.is_suspended = (not card.is_suspended) if suspended is None else suspended
        card.updated_at = datetime.now(UTC)
        return self._flashcard_repo.save(card)


class DeleteFlashcardUseCase:
    """Exclui definitivamente um Flashcard e limpa suas mídias no storage."""

    def __init__(
        self,
        flashcard_repo: IFlashcardRepository,
        media_storage: IMediaStorage | None = None,
    ) -> None:
        self._flashcard_repo = flashcard_repo
        self._media_storage = media_storage

    async def execute(self, user_id: UUID, flashcard_id: UUID) -> None:
        """Valida posse, exclui o registro e remove mídias associadas."""
        card = self._flashcard_repo.get_by_id(flashcard_id)
        if card is None:
            raise FlashcardNotFoundError("Flashcard não encontrado.")
        if card.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para excluir este flashcard.")

        media_keys = [m.key for m in (*card.front_media, *card.back_media)]
        self._flashcard_repo.delete(flashcard_id)
        if self._media_storage is not None:
            for key in set(media_keys):
                await self._media_storage.delete_object(key)


class ListDeckFlashcardsUseCase:
    """Navegador de Cartões (Card Browser) com filtros por estado, suspensão, busca e tag."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        media_storage: IMediaStorage | None = None,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._media_storage = media_storage

    async def execute(
        self,
        user_id: UUID,
        deck_id: UUID,
        include_subdecks: bool = True,
        state: str | None = None,
        suspended: bool | None = None,
        query: str | None = None,
        tag: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[FlashcardDTO]:
        """Lista cartões do baralho (e opcionalmente sub-baralhos) com URLs de mídia assinadas."""
        deck = self._deck_repo.get_by_id(deck_id)
        if deck is None:
            raise DeckNotFoundError("Baralho não encontrado.")
        if deck.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para listar cartões deste baralho.")

        deck_ids = (
            self._deck_repo.get_descendant_ids(user_id, deck_id) if include_subdecks else [deck_id]
        )
        cards = self._flashcard_repo.list_by_deck_ids(
            owner_id=user_id,
            deck_ids=deck_ids,
            state=state,
            suspended=suspended,
            query=query,
            tag=tag,
            limit=limit,
            offset=offset,
        )
        all_decks = self._deck_repo.list_by_owner(user_id)
        full_names = _deck_full_names(all_decks)
        return [
            await _to_flashcard_dto(c, full_names.get(c.deck_id, deck.name), self._media_storage)
            for c in cards
        ]


class GetNextDueFlashcardUseCase:
    """Seleciona o próximo Flashcard da fila Anki respeitando prioridades e cotas diárias."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        audit_repo: IReviewAuditRepository,
        clock_service: IClockService | None = None,
        media_storage: IMediaStorage | None = None,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._audit_repo = audit_repo
        self._clock = clock_service
        self._media_storage = media_storage

    async def execute(self, user_id: UUID, deck_id: UUID) -> NextDueFlashcardDTO:
        """Retorna próximo cartão elegível + contadores da sessão + preview FSRS 4 botões."""
        deck = self._deck_repo.get_by_id(deck_id)
        if deck is None:
            raise DeckNotFoundError("Baralho não encontrado.")
        if deck.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para estudar este baralho.")

        now = _now_utc(self._clock)
        learn_ahead_cutoff = now + _LEARN_AHEAD_WINDOW

        all_decks = self._deck_repo.list_by_owner(user_id)
        decks_by_id = {d.id: d for d in all_decks}
        full_names = _deck_full_names(all_decks)
        descendant_ids = self._deck_repo.get_descendant_ids(user_id, deck_id)

        today_reviews = self._audit_repo.count_today_flashcard_reviews_by_deck(user_id, now.date())
        rem_new: dict[UUID, int] = {}
        rem_rev: dict[UUID, int] = {}
        for did in descendant_ids:
            d = decks_by_id.get(did)
            if d is None:
                continue
            studied_new, studied_rev = today_reviews.get(did, (0, 0))
            rem_new[did] = max(0, d.new_cards_per_day - studied_new)
            rem_rev[did] = max(0, d.max_reviews_per_day - studied_rev)

        candidates = self._flashcard_repo.get_study_candidates(
            owner_id=user_id,
            deck_ids=descendant_ids,
            learn_ahead_cutoff=learn_ahead_cutoff,
        )

        due_learning: list[Flashcard] = []
        due_review_by_deck: dict[UUID, list[Flashcard]] = {}
        new_by_deck: dict[UUID, list[Flashcard]] = {}
        learn_ahead: list[Flashcard] = []

        for c in candidates:
            if c.state in ("LEARNING", "RELEARNING"):
                if c.due_at <= now:
                    due_learning.append(c)
                else:
                    learn_ahead.append(c)
            elif c.state == "REVIEW" and c.due_at <= now:
                if rem_rev.get(c.deck_id, 0) > 0:
                    due_review_by_deck.setdefault(c.deck_id, []).append(c)
            elif c.state == "NEW":
                if rem_new.get(c.deck_id, 0) > 0:
                    new_by_deck.setdefault(c.deck_id, []).append(c)

        capped_reviews: list[Flashcard] = []
        for did, items in due_review_by_deck.items():
            capped_reviews.extend(items[: rem_rev.get(did, 0)])

        capped_news: list[Flashcard] = []
        for did, items in new_by_deck.items():
            capped_news.extend(items[: rem_new.get(did, 0)])

        due_learning.sort(key=lambda c: (c.due_at, c.created_at, c.id))
        capped_reviews.sort(key=lambda c: (c.due_at, c.created_at, c.id))
        capped_news.sort(key=lambda c: (c.created_at, c.id))
        learn_ahead.sort(key=lambda c: (c.due_at, c.created_at, c.id))

        learning_count = len(due_learning) + len(learn_ahead)
        review_count = len(capped_reviews)
        new_count = len(capped_news)
        counts = StudyQueueCountsDTO(
            new_count=new_count,
            learning_count=learning_count,
            review_count=review_count,
            total_due=new_count + learning_count + review_count,
        )

        can_undo = (
            self._audit_repo.get_last_undoable_flashcard_review(
                user_id=user_id,
                deck_ids=descendant_ids,
            )
            is not None
        )

        selected: Flashcard | None = None
        for bucket in (due_learning, capped_reviews, capped_news, learn_ahead):
            if bucket:
                selected = bucket[0]
                break

        deck_display = full_names.get(deck.id, deck.name)
        if selected is None:
            active_cards = self._flashcard_repo.list_by_deck_ids(
                owner_id=user_id,
                deck_ids=descendant_ids,
                suspended=False,
                limit=500,
            )
            future_dues = [c.due_at for c in active_cards if c.state != "NEW" and c.due_at > now]
            next_due = min(future_dues) if future_dues else None
            return NextDueFlashcardDTO(
                card=None,
                preview_intervals={},
                counts=counts,
                can_undo=can_undo,
                deck_name=deck_display,
                next_due_at=next_due,
            )

        card_deck = decks_by_id.get(selected.deck_id, deck)
        previews = FSRSSchedulerService.preview_intervals(
            current=selected.fsrs_state(),
            now=now,
            config=card_deck.fsrs_config(),
        )
        dto = await _to_flashcard_dto(
            selected,
            full_names.get(selected.deck_id, deck.name),
            self._media_storage,
        )
        return NextDueFlashcardDTO(
            card=dto,
            preview_intervals=previews,
            counts=counts,
            can_undo=can_undo,
            deck_name=deck_display,
        )


class ReviewFlashcardUseCase:
    """Executa revisão FSRS-4.5 de um Flashcard e grava snapshot completo para Auditoria e Undo."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        audit_repo: IReviewAuditRepository,
        clock_service: IClockService | None = None,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._audit_repo = audit_repo
        self._clock = clock_service

    def execute(
        self,
        user_id: UUID,
        input_dto: ReviewFlashcardInputDTO,
    ) -> ReviewFlashcardResultDTO:
        """Avança/reagenda o cartão segundo FSRS-4.5 e registra log indelével."""
        rating = FSRSSchedulerService.validate_rating(input_dto.rating)
        card = self._flashcard_repo.get_by_id(input_dto.flashcard_id)
        if card is None:
            raise FlashcardNotFoundError("Flashcard não encontrado.")
        if card.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para revisar este flashcard.")
        if card.is_suspended:
            raise DomainValidationError(
                "Flashcard suspenso não pode ser revisado antes de reativar."
            )

        deck = self._deck_repo.get_by_id(card.deck_id)
        if deck is None:
            raise DeckNotFoundError("Baralho do flashcard não encontrado.")

        now = _now_utc(self._clock)
        before = card.fsrs_state()
        level_before = card.mastery_level
        after = FSRSSchedulerService.review(
            current=before,
            rating=rating,
            now=now,
            config=deck.fsrs_config(),
        )
        card.apply_fsrs_state(after)
        card.updated_at = now
        self._flashcard_repo.save(card)

        topic_snapshot = card.front_text.strip()[:120] if card.front_text.strip() else "(Mídia)"
        log = ReviewAuditLog(
            user_id=user_id,
            item_type="FLASHCARD",
            historical_collection_name=deck.name,
            historical_topic_name=topic_snapshot,
            review_date=now.date(),
            rating=rating,
            state_before=before.state,
            state_after=after.state,
            stability_before=before.stability,
            stability_after=after.stability,
            difficulty_before=before.difficulty,
            difficulty_after=after.difficulty,
            due_before=before.due_at,
            due_after=after.due_at,
            reps_before=before.reps,
            lapses_before=before.lapses,
            step_before=before.step_index,
            level_before=level_before,
            level_after=card.mastery_level,
            flashcard_id=card.id,
            deck_id=deck.id,
            evaluation_mode="ANKI_FSRS",
            is_undone=False,
            logged_at=now,
        )
        self._audit_repo.save(log)

        delta_seconds = max(0.0, (after.due_at - now).total_seconds())
        return ReviewFlashcardResultDTO(
            flashcard_id=card.id,
            rating=rating,
            state_before=before.state,
            state_after=after.state,
            stability_before=before.stability,
            stability_after=after.stability,
            difficulty_after=after.difficulty,
            due_at=after.due_at,
            interval_label=FSRSSchedulerService.format_interval(delta_seconds),
            mastery_level=card.mastery_level,
        )


class UndoLastFlashcardReviewUseCase:
    """Desfaz a última revisão de flashcard restaurando o estado FSRS exato anterior."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        audit_repo: IReviewAuditRepository,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._audit_repo = audit_repo

    def execute(
        self,
        user_id: UUID,
        deck_id: UUID | None = None,
    ) -> UndoFlashcardReviewResultDTO:
        """Restaura state/stability/difficulty/due_at/reps/lapses e marca o log is_undone."""
        deck_ids: list[UUID] | None = None
        if deck_id is not None:
            deck = self._deck_repo.get_by_id(deck_id)
            if deck is None:
                raise DeckNotFoundError("Baralho não encontrado.")
            if deck.owner_id != user_id:
                raise ResourceOwnershipError("Sem permissão para desfazer revisões neste baralho.")
            deck_ids = self._deck_repo.get_descendant_ids(user_id, deck_id)

        last_log = self._audit_repo.get_last_undoable_flashcard_review(
            user_id=user_id,
            deck_ids=deck_ids,
        )
        if last_log is None or last_log.flashcard_id is None:
            raise NoReviewToUndoError("Nenhuma revisão recente disponível para desfazer.")

        card = self._flashcard_repo.get_by_id(last_log.flashcard_id)
        if card is None:
            raise FlashcardNotFoundError("Flashcard da última revisão não existe mais.")
        if card.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para restaurar este flashcard.")

        restored_state = FSRSState(
            state=last_log.state_before,
            stability=last_log.stability_before,
            difficulty=last_log.difficulty_before,
            due_at=last_log.due_before,
            last_reviewed_at=None if last_log.reps_before == 0 else card.last_reviewed_at,
            reps=last_log.reps_before,
            lapses=last_log.lapses_before,
            step_index=last_log.step_before,
        )
        card.apply_fsrs_state(restored_state)
        card.updated_at = datetime.now(UTC)
        self._flashcard_repo.save(card)
        self._audit_repo.mark_undone(last_log.id)

        return UndoFlashcardReviewResultDTO(
            flashcard_id=card.id,
            restored_state=restored_state.state,
            restored_due_at=restored_state.due_at,
            undone_log_id=last_log.id,
        )


def infer_mime_from_extension(filename: str) -> str | None:
    """Resolve MIME suportado a partir da extensão de arquivo de mídia importada."""
    lower = filename.strip().lower()
    for ext, mime in _EXT_TO_MIME.items():
        if lower.endswith(ext):
            return normalize_mime_type(mime)
    return None
