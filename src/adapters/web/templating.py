"""Helper centralizado de templates Jinja2 e contadores de navegação Dark RPG."""

from datetime import timedelta
from pathlib import Path
from uuid import UUID

from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyDeckRepository,
    SqlAlchemyFlashcardRepository,
    SqlAlchemyQuestionProgressRepository,
    SqlAlchemyReviewAuditRepository,
)
from src.adapters.web.rpg_icons import get_rpg_icon_svg
from src.application.use_cases.deck_use_cases import GetDeckTreeUseCase
from src.infrastructure.clock import system_clock

templates_dir = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(templates_dir))
templates.env.globals["get_rpg_icon_svg"] = get_rpg_icon_svg


def get_nav_badges(db: Session, user_id: UUID) -> dict[str, int]:
    """Calcula contadores reais pendentes para as abas principais (Flashcards e Provações)."""
    now = system_clock.now()
    learn_ahead = now + timedelta(minutes=20)
    due_questions = SqlAlchemyQuestionProgressRepository(db).count_due_questions(
        user_id=user_id,
        now=now,
        learn_ahead_cutoff=learn_ahead,
    )
    deck_tree = GetDeckTreeUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        clock_service=system_clock,
    ).execute(user_id)
    due_flashcards = sum(root.due_today_count for root in deck_tree)
    return {
        "due_questions_count": due_questions,
        "due_flashcards_count": due_flashcards,
    }
