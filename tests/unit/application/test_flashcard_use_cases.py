"""Testes unitários de Flashcards FSRS-4.5, Mídias S3/Local e Undo."""

from datetime import timedelta
from uuid import uuid4

import pytest

from src.application.dto.deck_dto import CreateDeckDTO
from src.application.dto.flashcard_dto import (
    BatchCreateFlashcardsDTO,
    BatchFlashcardItemDTO,
    CreateFlashcardDTO,
    MediaItemInputDTO,
    ReviewFlashcardInputDTO,
    UpdateFlashcardDTO,
)
from src.application.use_cases.deck_use_cases import CreateDeckUseCase
from src.application.use_cases.flashcard_use_cases import (
    BatchCreateFlashcardsUseCase,
    CreateFlashcardUseCase,
    DeleteFlashcardUseCase,
    GetMediaBytesUseCase,
    GetNextDueFlashcardUseCase,
    ListDeckFlashcardsUseCase,
    RequestMediaUploadUseCase,
    ReviewFlashcardUseCase,
    ToggleSuspendFlashcardUseCase,
    UndoLastFlashcardReviewUseCase,
    UpdateFlashcardUseCase,
    UploadMediaBytesUseCase,
    infer_mime_from_extension,
)
from src.domain.entities import Flashcard
from src.domain.exceptions import (
    DeckNotFoundError,
    DomainValidationError,
    FlashcardNotFoundError,
    MediaValidationError,
    NoReviewToUndoError,
    ResourceOwnershipError,
)
from src.domain.fsrs import RATING_AGAIN, RATING_EASY, RATING_GOOD
from tests.unit.application.fakes import (
    FakeClockService,
    FakeDeckRepository,
    FakeFlashcardRepository,
    FakeMediaStorage,
    FakeReviewAuditRepository,
)


@pytest.mark.anyio
async def test_media_upload_presign_put_and_get_ownership() -> None:
    """Valida presign, upload direto, leitura por extensão e bloqueio IDOR."""
    owner = uuid4()
    other = uuid4()
    storage = FakeMediaStorage()

    spec = await RequestMediaUploadUseCase(storage).execute(
        owner, "image", "image/png", "card.png", 128
    )
    assert spec.key.startswith(f"users/{owner}/image/")

    preview = await UploadMediaBytesUseCase(storage).execute(
        owner, spec.key, b"PNG_BYTES", "image/png"
    )
    assert spec.key in preview

    raw, mime = await GetMediaBytesUseCase(storage).execute(owner, spec.key)
    assert raw == b"PNG_BYTES"
    assert mime == "image/png"
    assert infer_mime_from_extension("audio.mp3") == "audio/mpeg"
    assert infer_mime_from_extension("doc.pdf") is None

    with pytest.raises(MediaValidationError):
        await UploadMediaBytesUseCase(storage).execute(
            owner, f"users/{owner}/bad", b"1", "image/png"
        )
    with pytest.raises(ResourceOwnershipError):
        await GetMediaBytesUseCase(storage).execute(other, spec.key)


@pytest.mark.anyio
async def test_flashcard_crud_batch_suspend_and_browser() -> None:
    """Valida criação unitária com mídia, lote CSV/TSV, edição, suspensão e navegador."""
    owner = uuid4()
    other = uuid4()
    clock = FakeClockService()
    deck_repo = FakeDeckRepository()
    fc_repo = FakeFlashcardRepository()
    storage = FakeMediaStorage()

    deck = CreateDeckUseCase(deck_repo).execute(owner, CreateDeckDTO(name="Idiomas::Espanhol"))
    other_deck = CreateDeckUseCase(deck_repo).execute(other, CreateDeckDTO(name="Alheio"))

    media_key = f"users/{owner}/image/pic.png"
    await storage.put_bytes(media_key, b"123", "image/png")

    create_uc = CreateFlashcardUseCase(deck_repo, fc_repo, clock, storage)
    created = await create_uc.execute(
        owner,
        CreateFlashcardDTO(
            deck_id=deck.id,
            front_text="Hola",
            back_text="Olá",
            front_media=[
                MediaItemInputDTO(
                    key=media_key,
                    media_type="image",
                    mime_type="image/png",
                    filename="pic.png",
                    size_bytes=3,
                )
            ],
            tags=["basico", "saudacao"],
        ),
    )
    assert created.deck_name == "Espanhol"
    assert len(created.front_media) == 1

    with pytest.raises(DeckNotFoundError):
        await create_uc.execute(
            owner, CreateFlashcardDTO(deck_id=uuid4(), front_text="A", back_text="B")
        )
    with pytest.raises(ResourceOwnershipError):
        await create_uc.execute(
            owner, CreateFlashcardDTO(deck_id=other_deck.id, front_text="A", back_text="B")
        )

    # Lote com TSV (#separator:tab), CSV com cabeçalho e semicolon
    batch_uc = BatchCreateFlashcardsUseCase(deck_repo, fc_repo, clock)
    ids = batch_uc.execute(
        owner,
        BatchCreateFlashcardsDTO(
            deck_id=deck.id,
            items=[
                BatchFlashcardItemDTO(front_text="Gracias", back_text="Obrigado", tags=["cortesia"])
            ],
            csv_text="#separator:tab\nfront\tback\ttags\nBuenos días\tBom dia\tsaudacao\nIncompleta\n\tVazia",
        ),
    )
    assert len(ids) == 2

    ids_semi = batch_uc.execute(
        owner,
        BatchCreateFlashcardsDTO(deck_id=deck.id, csv_text="Noche;Noite;tempo"),
    )
    assert len(ids_semi) == 1

    ids_comma = batch_uc.execute(
        owner,
        BatchCreateFlashcardsDTO(deck_id=deck.id, csv_text="#separator:comma\nSol,Sol"),
    )
    assert len(ids_comma) == 1

    with pytest.raises(DomainValidationError):
        batch_uc.execute(
            owner, BatchCreateFlashcardsDTO(deck_id=deck.id, csv_text="#comment only\n")
        )

    # Edição e movimentação
    deck2 = CreateDeckUseCase(deck_repo).execute(owner, CreateDeckDTO(name="Destino"))
    upd_uc = UpdateFlashcardUseCase(deck_repo, fc_repo, clock, storage)
    updated = await upd_uc.execute(
        owner,
        created.id,
        UpdateFlashcardDTO(
            deck_id=deck2.id,
            front_text="Hola!",
            back_text="Olá!",
            tags=["atualizada"],
            autoplay_audio=False,
            is_suspended=False,
        ),
    )
    assert updated.front_text == "Hola!"
    assert updated.deck_id == deck2.id

    with pytest.raises(ResourceOwnershipError):
        await upd_uc.execute(other, created.id, UpdateFlashcardDTO(front_text="X", back_text="Y"))

    # Suspender e listar com filtros
    susp = ToggleSuspendFlashcardUseCase(fc_repo).execute(owner, created.id)
    assert susp.is_suspended is True

    browser = await ListDeckFlashcardsUseCase(deck_repo, fc_repo, storage).execute(
        owner, deck2.id, suspended=True, query="Hola", tag="atualizada"
    )
    assert len(browser) == 1

    await DeleteFlashcardUseCase(fc_repo, storage).execute(owner, created.id)
    assert media_key not in storage.objects
    with pytest.raises(FlashcardNotFoundError):
        await DeleteFlashcardUseCase(fc_repo, storage).execute(owner, created.id)


@pytest.mark.anyio
async def test_study_queue_review_and_lossless_undo() -> None:
    """Valida prioridades Anki, cotas diárias, preview FSRS-4.5, Undo e Inbox Zero."""
    owner = uuid4()
    clock = FakeClockService()
    now = clock.now()
    deck_repo = FakeDeckRepository()
    fc_repo = FakeFlashcardRepository()
    audit_repo = FakeReviewAuditRepository()
    storage = FakeMediaStorage()

    deck = CreateDeckUseCase(deck_repo).execute(
        owner, CreateDeckDTO(name="Biologia", new_cards_per_day=5, max_reviews_per_day=10)
    )
    created = await CreateFlashcardUseCase(deck_repo, fc_repo, clock, storage).execute(
        owner, CreateFlashcardDTO(deck_id=deck.id, front_text="ATP", back_text="Energia celular")
    )

    next_uc = GetNextDueFlashcardUseCase(deck_repo, fc_repo, audit_repo, clock, storage)
    review_uc = ReviewFlashcardUseCase(deck_repo, fc_repo, audit_repo, clock)
    undo_uc = UndoLastFlashcardReviewUseCase(deck_repo, fc_repo, audit_repo)

    q1 = await next_uc.execute(owner, deck.id)
    assert q1.card is not None
    assert q1.card.id == created.id
    assert q1.counts.new_count == 1
    assert set(q1.preview_intervals.keys()) == {1, 2, 3, 4}

    # Avalia com AGAIN -> passa para LEARNING (+1m) -> aparece em learn-ahead imediatamente
    res_again = review_uc.execute(
        owner, ReviewFlashcardInputDTO(flashcard_id=created.id, rating=RATING_AGAIN)
    )
    assert res_again.state_after == "LEARNING"

    q2 = await next_uc.execute(owner, deck.id)
    assert q2.card is not None
    assert q2.can_undo is True
    assert q2.counts.learning_count == 1

    # Avalia com EASY -> gradua para REVIEW futuro
    clock.set_now(now + timedelta(minutes=2))
    res_easy = review_uc.execute(
        owner, ReviewFlashcardInputDTO(flashcard_id=created.id, rating=RATING_EASY)
    )
    assert res_easy.state_after == "REVIEW"

    # Fila vazia -> Inbox Zero mostra next_due_at
    q_empty = await next_uc.execute(owner, deck.id)
    assert q_empty.card is None
    assert q_empty.next_due_at is not None

    # Undo restaura exatamente para LEARNING (revisão imediatamente anterior)
    undone = undo_uc.execute(owner, deck_id=deck.id)
    assert undone.restored_state == "LEARNING"

    # Segundo Undo restaura de LEARNING de volta para NEW!
    undone2 = undo_uc.execute(owner, deck_id=deck.id)
    assert undone2.restored_state == "NEW"

    with pytest.raises(NoReviewToUndoError):
        undo_uc.execute(owner, deck_id=deck.id)

    # Cartão suspenso não pode ser revisado
    ToggleSuspendFlashcardUseCase(fc_repo).execute(owner, created.id, suspended=True)
    with pytest.raises(DomainValidationError, match="suspenso"):
        review_uc.execute(
            owner, ReviewFlashcardInputDTO(flashcard_id=created.id, rating=RATING_GOOD)
        )

    # REVIEW devido direto
    ToggleSuspendFlashcardUseCase(fc_repo).execute(owner, created.id, suspended=False)
    fc_direct = Flashcard(
        deck_id=deck.id,
        owner_id=owner,
        front_text="DNA",
        back_text="Ácido nucleico",
        state="REVIEW",
        stability=10.0,
        difficulty=5.0,
        due_at=now - timedelta(hours=1),
    )
    fc_repo.save(fc_direct)
    q_rev = await next_uc.execute(owner, deck.id)
    assert q_rev.counts.review_count == 1
