"""Testes unitários dos casos de uso de Performance FSRS Unificada e Exportação LGPD."""

import json
from datetime import timedelta
from uuid import uuid4

import pytest

from src.application.use_cases.performance_use_cases import (
    ExportUserDataUseCase,
    GetUserStudyStatisticsUseCase,
    ListUserReviewAuditLogsUseCase,
)
from src.domain.entities import (
    Deck,
    Flashcard,
    Question,
    ReviewAuditLog,
    StudyMap,
    StudyNode,
    User,
    UserQuestionProgress,
)
from src.domain.exceptions import DomainValidationError
from tests.unit.application.fakes import (
    FakeClockService,
    FakeDeckRepository,
    FakeFlashcardRepository,
    FakeQuestionProgressRepository,
    FakeQuestionRepository,
    FakeReviewAuditRepository,
    FakeStudyMapRepository,
    FakeStudyNodeRepository,
    FakeUserRepository,
)


def test_statistics_logs_and_csv_json_export_lgpd() -> None:
    """Valida métricas FSRS, paginação e proteção contra CSV Formula Injection."""
    clock = FakeClockService()
    now = clock.now()
    user_repo = FakeUserRepository()
    user = User(google_sub="sub-exp", email="exp@example.com", name="Exportador")
    user_repo.save(user)

    deck_repo = FakeDeckRepository()
    fc_repo = FakeFlashcardRepository()
    map_repo = FakeStudyMapRepository()
    node_repo = FakeStudyNodeRepository()
    q_repo = FakeQuestionRepository()
    prog_repo = FakeQuestionProgressRepository(q_repo, node_repo, map_repo)
    audit_repo = FakeReviewAuditRepository()

    deck = deck_repo.save(Deck(owner_id=user.id, name="=MALICIOUS_FORMULA"))
    fc = fc_repo.save(
        Flashcard(
            deck_id=deck.id,
            owner_id=user.id,
            front_text="+HYPERLINK(1)",
            back_text="-cmd|calc",
            tags=("a", "b"),
            state="REVIEW",
            stability=25.0,
            difficulty=4.0,
            due_at=now + timedelta(days=2),
        )
    )
    smap = map_repo.save(StudyMap(owner_id=user.id, title="Mapa"))
    node = node_repo.save(StudyNode(map_id=smap.id, title="Nó"))
    q = Question(owner_id=user.id, node_id=node.id, prompt="P?", expected_answer="R.")
    q_repo.save(q)
    prog_repo.save(UserQuestionProgress(user_id=user.id, question_id=q.id, state="NEW", due_at=now))

    audit_repo.save(
        ReviewAuditLog(
            user_id=user.id,
            item_type="FLASHCARD",
            historical_collection_name=deck.name,
            historical_topic_name=fc.front_text,
            review_date=now.date(),
            rating=3,
            state_before="NEW",
            state_after="REVIEW",
            stability_before=0.0,
            stability_after=25.0,
            difficulty_before=0.0,
            difficulty_after=4.0,
            due_before=now,
            due_after=now + timedelta(days=2),
            level_before=0,
            level_after=4,
            flashcard_id=fc.id,
            deck_id=deck.id,
            logged_at=now,
        )
    )
    audit_repo.save(
        ReviewAuditLog(
            user_id=user.id,
            item_type="QUESTION",
            historical_collection_name=smap.title,
            historical_topic_name=node.title,
            review_date=now.date(),
            rating=1,
            state_before="REVIEW",
            state_after="RELEARNING",
            stability_before=10.0,
            stability_after=2.0,
            difficulty_before=4.0,
            difficulty_after=6.0,
            due_before=now,
            due_after=now,
            level_before=3,
            level_after=1,
            question_id=q.id,
            map_id=smap.id,
            node_id=node.id,
            logged_at=now + timedelta(seconds=1),
        )
    )

    stats = GetUserStudyStatisticsUseCase(audit_repo, prog_repo, fc_repo, clock).execute(user.id)
    assert stats.mature_items_count == 1
    assert stats.flashcards_mature_count == 1
    assert stats.total_reviews_count == 2
    assert len(stats.forecast_next_7_days) == 7

    logs_page = ListUserReviewAuditLogsUseCase(audit_repo).execute(user.id, page=1, page_size=10)
    assert logs_page.total_items == 2
    assert logs_page.items[0].is_regressed is True
    assert logs_page.items[1].is_promoted is True

    exp_uc = ExportUserDataUseCase(
        audit_repo, deck_repo, fc_repo, q_repo, prog_repo, map_repo, node_repo, user_repo
    )
    csv_dto = exp_uc.execute(user.id, "csv")
    csv_body = "".join(csv_dto.content)
    assert "'=MALICIOUS_FORMULA" in csv_body
    assert "'+HYPERLINK(1)" in csv_body
    assert "'-cmd|calc" in csv_body

    json_dto = exp_uc.execute(user.id, "json")
    parsed = json.loads("".join(json_dto.content))
    assert parsed["algorithm"] == "FSRS-4.5"
    assert len(parsed["flashcards"]) == 1
    assert len(parsed["questions"]) == 1
    assert len(parsed["review_audit_logs"]) == 2

    with pytest.raises(DomainValidationError):
        exp_uc.execute(uuid4(), "xml")
