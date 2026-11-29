"""Testes unitários de Question e UserQuestionProgress sob motor FSRS-4.5."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.domain.entities import Question, UserQuestionProgress
from src.domain.exceptions import InvalidExpectedAnswerError, InvalidPromptError
from src.domain.fsrs import RATING_EASY, FSRSConfig, FSRSSchedulerService, FSRSState


def test_question_creation_and_validation() -> None:
    """Valida normalização e limites de caracteres de enunciado e gabarito."""
    uid, nid = uuid4(), uuid4()
    q = Question(
        owner_id=uid, node_id=nid, prompt="  O que é FSRS?  ", expected_answer="  Algoritmo  "
    )
    assert q.prompt == "O que é FSRS?"
    assert q.expected_answer == "Algoritmo"

    with pytest.raises(InvalidPromptError):
        Question(owner_id=uid, node_id=nid, prompt="   ", expected_answer="ok")
    with pytest.raises(InvalidPromptError):
        Question(owner_id=uid, node_id=nid, prompt="x" * 10_001, expected_answer="ok")
    with pytest.raises(InvalidExpectedAnswerError):
        Question(owner_id=uid, node_id=nid, prompt="ok", expected_answer="   ")
    with pytest.raises(InvalidExpectedAnswerError):
        Question(owner_id=uid, node_id=nid, prompt="ok", expected_answer="y" * 10_001)


def test_user_question_progress_fsrs_transitions() -> None:
    """Valida projection FSRSState, apply_fsrs_state, current_level e next_review_date."""
    now = datetime(2026, 11, 29, 14, 0, tzinfo=UTC)
    prog = UserQuestionProgress(user_id=uuid4(), question_id=uuid4(), state="NEW", due_at=now)
    assert prog.current_level == 0
    assert prog.next_review_date == now.date()

    after = FSRSSchedulerService.review(prog.fsrs_state(), RATING_EASY, now, FSRSConfig())
    prog.apply_fsrs_state(after)
    assert prog.state == "REVIEW"
    assert prog.stability > 0.0
    assert prog.current_level >= 1

    mature = FSRSState(
        state="REVIEW",
        stability=25.0,
        difficulty=4.0,
        due_at=now + timedelta(days=25),
        last_reviewed_at=now,
        reps=5,
        lapses=0,
        step_index=0,
    )
    prog.apply_fsrs_state(mature)
    assert prog.current_level == 4
