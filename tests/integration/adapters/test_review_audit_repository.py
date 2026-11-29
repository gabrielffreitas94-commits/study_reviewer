"""Testes de integração de ReviewAuditLog SQLAlchemy (streaming, cotas e Undo)."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyDeckRepository,
    SqlAlchemyFlashcardRepository,
    SqlAlchemyReviewAuditRepository,
    SqlAlchemyUserRepository,
)
from src.domain.entities import Deck, Flashcard, ReviewAuditLog, User


def test_review_audit_repository_queries_and_undo(db_session: Session) -> None:
    """Valida filtros, stream, contagem diária por baralho, lookup Undo e mark_undone."""
    user = User(google_sub="sub-aud", email="aud@example.com", name="Auditor")
    SqlAlchemyUserRepository(db_session).save(user)
    deck = SqlAlchemyDeckRepository(db_session).save(Deck(owner_id=user.id, name="Química"))
    fc = SqlAlchemyFlashcardRepository(db_session).save(
        Flashcard(deck_id=deck.id, owner_id=user.id, front_text="H2O", back_text="Água")
    )
    db_session.commit()

    repo = SqlAlchemyReviewAuditRepository(db_session)
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)

    log_new = ReviewAuditLog(
        user_id=user.id,
        item_type="FLASHCARD",
        historical_collection_name="Química",
        historical_topic_name="H2O",
        review_date=now.date(),
        rating=3,
        state_before="NEW",
        state_after="LEARNING",
        stability_before=0.0,
        stability_after=2.0,
        difficulty_before=0.0,
        difficulty_after=5.0,
        due_before=now,
        due_after=now,
        flashcard_id=fc.id,
        deck_id=deck.id,
        logged_at=now,
    )
    log_rev = ReviewAuditLog(
        user_id=user.id,
        item_type="FLASHCARD",
        historical_collection_name="Química",
        historical_topic_name="H2O rev",
        review_date=now.date(),
        rating=4,
        state_before="REVIEW",
        state_after="REVIEW",
        stability_before=10.0,
        stability_after=25.0,
        difficulty_before=5.0,
        difficulty_after=4.5,
        due_before=now,
        due_after=now,
        flashcard_id=fc.id,
        deck_id=deck.id,
        logged_at=now.replace(second=5),
    )
    repo.save(log_new)
    repo.save(log_rev)
    db_session.commit()

    assert repo.count_by_user(user.id, item_type="FLASHCARD", deck_id=deck.id) == 2
    assert len(repo.list_by_user(user.id, item_type="FLASHCARD", deck_id=deck.id)) == 2
    assert len(repo.get_all_by_user(user.id)) == 2
    assert len(list(repo.stream_by_user(user.id, chunk_size=1))) == 2
    assert repo.get_active_dates_count(user.id) == 1
    assert repo.count_today_flashcard_reviews_by_deck(user.id, now.date())[deck.id] == (1, 1)

    last = repo.get_last_undoable_flashcard_review(user.id, deck_ids=[deck.id])
    assert last is not None
    assert last.id == log_rev.id

    repo.mark_undone(log_rev.id)
    repo.mark_undone(uuid4())
    db_session.commit()

    last2 = repo.get_last_undoable_flashcard_review(user.id, deck_ids=[deck.id])
    assert last2 is not None
    assert last2.id == log_new.id
