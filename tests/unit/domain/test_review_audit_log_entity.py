"""Testes unitários da entidade ReviewAuditLog."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from src.domain.entities import ReviewAuditLog
from src.domain.exceptions import DomainValidationError


def test_review_audit_log_creation_and_properties() -> None:
    """Valida criação de snapshot FSRS para flashcards e perguntas e suas propriedades."""
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    fc_log = ReviewAuditLog(
        user_id=uuid4(),
        item_type="FLASHCARD",
        historical_collection_name="Inglês",
        historical_topic_name="Vocabulário",
        review_date=date(2026, 11, 29),
        rating=3,
        state_before="NEW",
        state_after="LEARNING",
        stability_before=0.0,
        stability_after=2.5,
        difficulty_before=0.0,
        difficulty_after=5.0,
        due_before=now,
        due_after=now,
        level_before=0,
        level_after=1,
        flashcard_id=uuid4(),
        deck_id=uuid4(),
    )
    assert fc_log.item_type == "FLASHCARD"
    assert fc_log.is_promoted is True
    assert fc_log.is_regressed is False
    assert fc_log.rating_label == "Bom"

    reg_log = ReviewAuditLog(
        user_id=None,
        item_type="QUESTION",
        historical_collection_name="Matemática",
        historical_topic_name="Gradiente",
        review_date=date(2026, 11, 29),
        rating=1,
        state_before="REVIEW",
        state_after="RELEARNING",
        stability_before=25.0,
        stability_after=4.0,
        difficulty_before=4.0,
        difficulty_after=6.5,
        due_before=now,
        due_after=now,
        level_before=4,
        level_after=2,
        question_id=uuid4(),
    )
    assert reg_log.is_regressed is True


def test_review_audit_log_validation_errors() -> None:
    """Rejeita invariantes inválidas em ReviewAuditLog."""
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    base_kwargs: dict[str, object] = {
        "user_id": uuid4(),
        "item_type": "FLASHCARD",
        "historical_collection_name": "Deck",
        "historical_topic_name": "Front",
        "review_date": date.today(),
        "rating": 3,
        "state_before": "NEW",
        "state_after": "LEARNING",
        "stability_before": 0.0,
        "stability_after": 1.0,
        "difficulty_before": 0.0,
        "difficulty_after": 5.0,
        "due_before": now,
        "due_after": now,
    }
    bad_cases: list[dict[str, object]] = [
        {"item_type": "INVALID"},
        {"rating": 9},
        {"state_before": "BROKEN"},
        {"level_after": 7},
        {"historical_collection_name": "   "},
        {"historical_topic_name": "   "},
        {"evaluation_mode": "AI_GRADER"},
    ]
    for override in bad_cases:
        merged = {**base_kwargs, **override}
        with pytest.raises(DomainValidationError):
            ReviewAuditLog(**merged)  # type: ignore[arg-type]
