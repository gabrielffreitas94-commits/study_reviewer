"""Testes unitários para StudyStatisticsCalculatorService (FSRS-4.5 Unificado)."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from src.domain.entities import Flashcard, ReviewAuditLog, UserQuestionProgress
from src.domain.services import StudyStatisticsCalculatorService


def test_compute_metrics_empty_state() -> None:
    """Com histórico vazio, métricas retornam zeros e previsão de 7 dias completa."""
    ref = date(2026, 11, 29)
    stats = StudyStatisticsCalculatorService.compute_metrics([], [], [], reference_date=ref)
    assert stats.total_reviews_count == 0
    assert stats.true_retention_rate == 0.0
    assert stats.mature_items_count == 0
    assert len(stats.forecast_next_7_days) == 7
    assert stats.srs_distribution[0] == 0


def test_compute_metrics_unified_flashcards_questions_and_undone_logs() -> None:
    """Consolida métricas FSRS de flashcards + questões ignorando logs desfeitos."""
    uid = uuid4()
    did = uuid4()
    qid1, qid2 = uuid4(), uuid4()
    fc1, fc2 = uuid4(), uuid4()
    ref = date(2026, 11, 29)
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)

    logs = [
        ReviewAuditLog(
            user_id=uid,
            item_type="FLASHCARD",
            historical_collection_name="Inglês",
            historical_topic_name="Word 1",
            review_date=date(2026, 11, 28),
            rating=3,
            state_before="REVIEW",
            state_after="REVIEW",
            stability_before=15.0,
            stability_after=25.0,
            difficulty_before=4.0,
            difficulty_after=4.0,
            due_before=now,
            due_after=now + timedelta(days=25),
            flashcard_id=fc1,
            deck_id=did,
        ),
        ReviewAuditLog(
            user_id=uid,
            item_type="FLASHCARD",
            historical_collection_name="Inglês",
            historical_topic_name="Word 1 lapse",
            review_date=date(2026, 11, 29),
            rating=1,
            state_before="REVIEW",
            state_after="RELEARNING",
            stability_before=25.0,
            stability_after=5.0,
            difficulty_before=4.0,
            difficulty_after=6.0,
            due_before=now,
            due_after=now + timedelta(minutes=10),
            flashcard_id=fc1,
            deck_id=did,
        ),
        ReviewAuditLog(
            user_id=uid,
            item_type="QUESTION",
            historical_collection_name="Matemática",
            historical_topic_name="Derivadas",
            review_date=date(2026, 11, 29),
            rating=1,
            state_before="REVIEW",
            state_after="RELEARNING",
            stability_before=22.0,
            stability_after=4.0,
            difficulty_before=5.0,
            difficulty_after=6.5,
            due_before=now,
            due_after=now + timedelta(minutes=10),
            question_id=qid1,
        ),
        # Log desfeito (Undo) não entra nos totais nem na retenção
        ReviewAuditLog(
            user_id=uid,
            item_type="FLASHCARD",
            historical_collection_name="Inglês",
            historical_topic_name="Undone",
            review_date=date(2026, 11, 29),
            rating=1,
            state_before="NEW",
            state_after="LEARNING",
            stability_before=0.0,
            stability_after=0.1,
            difficulty_before=0.0,
            difficulty_after=7.0,
            due_before=now,
            due_after=now,
            flashcard_id=fc2,
            deck_id=did,
            is_undone=True,
        ),
    ]

    progresses = [
        UserQuestionProgress(user_id=uid, question_id=qid1, state="NEW", due_at=now),
        UserQuestionProgress(
            user_id=uid,
            question_id=qid2,
            state="REVIEW",
            stability=30.0,
            difficulty=4.0,
            due_at=now + timedelta(days=2),
        ),
        UserQuestionProgress(
            user_id=uid,
            question_id=uuid4(),
            state="LEARNING",
            stability=3.0,
            difficulty=5.0,
            due_at=now + timedelta(days=2),
        ),
    ]

    flashcards = [
        Flashcard(
            id=fc1,
            deck_id=did,
            owner_id=uid,
            front_text="F1",
            back_text="B1",
            state="REVIEW",
            stability=25.0,
            difficulty=4.0,
            due_at=now + timedelta(days=1),
        ),
        Flashcard(
            id=fc2,
            deck_id=did,
            owner_id=uid,
            front_text="F2",
            back_text="B2",
            state="LEARNING",
            stability=2.0,
            difficulty=5.0,
            due_at=now + timedelta(days=3),
        ),
        Flashcard(
            deck_id=did,
            owner_id=uid,
            front_text="Suspended",
            back_text="Hidden",
            is_suspended=True,
            state="NEW",
            due_at=now,
        ),
    ]

    stats = StudyStatisticsCalculatorService.compute_metrics(
        logs=logs,
        progresses=progresses,
        flashcards=flashcards,
        reference_date=ref,
    )
    assert stats.total_reviews_count == 3
    assert stats.true_retention_rate == 33.33
    assert stats.flashcards_mature_count == 1
    assert stats.questions_mature_count == 1
    assert stats.mature_items_count == 2
    assert stats.young_items_count == 2
    assert stats.new_items_count == 1
    assert stats.active_days_count == 2
    assert stats.forecast_next_7_days[date(2026, 11, 30)] == 1
    assert stats.forecast_next_7_days[date(2026, 12, 1)] == 2
    assert stats.forecast_next_7_days[date(2026, 12, 2)] == 1
    assert len(stats.collection_performances) == 2
    assert len(stats.mature_evolution_timeline) == 2
