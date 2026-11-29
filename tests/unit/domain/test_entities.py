"""Testes unitários de MediaItem, Deck e Flashcard (Anki FSRS-4.5)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.domain.entities import (
    MAX_AUDIO_BYTES,
    MAX_IMAGE_BYTES,
    Deck,
    Flashcard,
    MediaItem,
)
from src.domain.exceptions import DomainValidationError, MediaValidationError
from src.domain.fsrs import RATING_EASY, FSRSConfig, FSRSSchedulerService, FSRSState


def test_media_item_validation_image_and_audio() -> None:
    """Valida criação e limites de MediaItem para imagem e áudio."""
    img = MediaItem(
        key="users/u/image/a.png",
        media_type="image",
        mime_type="image/png",
        filename="diagrama.png",
        size_bytes=1024,
    )
    assert img.media_type == "image"

    aud = MediaItem(
        key="users/u/audio/v.webm",
        media_type="AUDIO",
        mime_type="audio/webm",
        filename="voz.webm",
        size_bytes=2048,
    )
    assert aud.media_type == "audio"

    with pytest.raises(MediaValidationError, match="Chave"):
        MediaItem(
            key="  ", media_type="image", mime_type="image/png", filename="a.png", size_bytes=1
        )
    with pytest.raises(MediaValidationError, match="Tipo de mídia"):
        MediaItem(
            key="k", media_type="video", mime_type="video/mp4", filename="v.mp4", size_bytes=10
        )
    with pytest.raises(MediaValidationError, match="Nome do arquivo"):
        MediaItem(key="k", media_type="image", mime_type="image/png", filename="  ", size_bytes=10)
    with pytest.raises(MediaValidationError, match="Tamanho"):
        MediaItem(
            key="k", media_type="image", mime_type="image/png", filename="a.png", size_bytes=0
        )
    with pytest.raises(MediaValidationError, match="MIME type de imagem"):
        MediaItem(
            key="k", media_type="image", mime_type="image/svg+xml", filename="x.svg", size_bytes=10
        )
    with pytest.raises(MediaValidationError, match="10 MB"):
        MediaItem(
            key="k",
            media_type="image",
            mime_type="image/png",
            filename="big.png",
            size_bytes=MAX_IMAGE_BYTES + 1,
        )
    with pytest.raises(MediaValidationError, match="MIME type de áudio"):
        MediaItem(
            key="k", media_type="audio", mime_type="audio/flac", filename="x.flac", size_bytes=10
        )
    with pytest.raises(MediaValidationError, match="20 MB"):
        MediaItem(
            key="k",
            media_type="audio",
            mime_type="audio/mpeg",
            filename="big.mp3",
            size_bytes=MAX_AUDIO_BYTES + 1,
        )


def test_deck_validation_and_fsrs_config() -> None:
    """Valida invariantes do Baralho hierárquico e projeção de FSRSConfig."""
    uid = uuid4()
    did = uuid4()
    deck = Deck(id=did, owner_id=uid, name="  Inglês  ", description="   ")
    assert deck.name == "Inglês"
    assert deck.description is None
    cfg = deck.fsrs_config()
    assert cfg.desired_retention == 0.90

    with pytest.raises(DomainValidationError, match="Nome"):
        Deck(owner_id=uid, name="   ")
    with pytest.raises(DomainValidationError, match="pai de si mesmo"):
        Deck(id=did, owner_id=uid, name="Ciclo", parent_id=did)
    with pytest.raises(DomainValidationError, match="novos cartões"):
        Deck(owner_id=uid, name="Deck", new_cards_per_day=10000)
    with pytest.raises(DomainValidationError, match="revisões"):
        Deck(owner_id=uid, name="Deck", max_reviews_per_day=-1)
    with pytest.raises(DomainValidationError, match="Retenção"):
        Deck(owner_id=uid, name="Deck", desired_retention=0.50)


def test_flashcard_content_media_and_fsrs_methods() -> None:
    """Valida criação, mídia-only, edição e transições FSRS no Flashcard."""
    uid, did = uuid4(), uuid4()
    now = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    card = Flashcard(
        deck_id=did,
        owner_id=uid,
        front_text="Pergunta",
        back_text="Resposta",
        tags=("tag1", "tag1", " tag2 "),
        due_at=now,
    )
    assert card.tags == ("tag1", "tag2")
    assert card.mastery_level == 0
    assert card.is_mature is False

    # Cartão apenas com imagem na frente e áudio no verso é válido
    img = MediaItem(
        key="users/1/image/1.png",
        media_type="image",
        mime_type="image/png",
        filename="1.png",
        size_bytes=50,
    )
    aud = MediaItem(
        key="users/1/audio/2.mp3",
        media_type="audio",
        mime_type="audio/mpeg",
        filename="2.mp3",
        size_bytes=50,
    )
    media_card = Flashcard(
        deck_id=did,
        owner_id=uid,
        front_text="",
        back_text="",
        front_media=(img,),
        back_media=(aud,),
    )
    assert media_card.front_media == (img,)

    with pytest.raises(DomainValidationError, match="frente"):
        Flashcard(deck_id=did, owner_id=uid, front_text="  ", back_text="ok")
    with pytest.raises(DomainValidationError, match="verso"):
        Flashcard(deck_id=did, owner_id=uid, front_text="ok", back_text="  ")
    with pytest.raises(DomainValidationError, match="50"):
        Flashcard(deck_id=did, owner_id=uid, front_text="ok", back_text="ok", tags=("t" * 51,))
    with pytest.raises(DomainValidationError, match="20 tags"):
        Flashcard(
            deck_id=did,
            owner_id=uid,
            front_text="ok",
            back_text="ok",
            tags=tuple(f"t{i}" for i in range(21)),
        )
    with pytest.raises(DomainValidationError, match="10.000"):
        Flashcard(deck_id=did, owner_id=uid, front_text="a" * 10_001, back_text="ok")
    with pytest.raises(DomainValidationError, match="10.000"):
        Flashcard(deck_id=did, owner_id=uid, front_text="ok", back_text="b" * 10_001)
    with pytest.raises(DomainValidationError, match="10 mídias"):
        Flashcard(
            deck_id=did,
            owner_id=uid,
            front_text="ok",
            back_text="ok",
            front_media=tuple(img for _ in range(11)),
        )

    card.update_content(
        front_text="Nova Frente",
        back_text="Novo Verso",
        front_media=(img,),
        back_media=(),
        tags=("python", "srs"),
        autoplay_audio=False,
    )
    assert card.front_text == "Nova Frente"
    assert card.autoplay_audio is False

    after = FSRSSchedulerService.review(card.fsrs_state(), RATING_EASY, now, FSRSConfig())
    card.apply_fsrs_state(after)
    assert card.state == "REVIEW"

    card.apply_fsrs_state(
        FSRSState(
            state="REVIEW",
            stability=22.0,
            difficulty=4.0,
            due_at=now + timedelta(days=22),
            last_reviewed_at=now,
            reps=3,
            lapses=0,
            step_index=0,
        )
    )
    assert card.is_mature is True
    assert card.mastery_level >= 4
