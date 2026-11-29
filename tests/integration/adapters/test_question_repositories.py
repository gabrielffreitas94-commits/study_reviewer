"""Testes de integração de Question e UserQuestionProgress SQLAlchemy (FSRS-4.5)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyQuestionProgressRepository,
    SqlAlchemyQuestionRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
    SqlAlchemyUserRepository,
)
from src.domain.entities import (
    Question,
    StudyMap,
    StudyNode,
    User,
)


def test_question_and_progress_repositories(db_session: Session) -> None:
    """Valida fila de devidos por prioridade Anki, inicialização em lote e contagem."""
    user = User(google_sub="sub-q", email="q@example.com", name="Questão")
    SqlAlchemyUserRepository(db_session).save(user)
    smap = SqlAlchemyStudyMapRepository(db_session).save(StudyMap(owner_id=user.id, title="Mapa Q"))
    node = SqlAlchemyStudyNodeRepository(db_session).save(StudyNode(map_id=smap.id, title="Nó Q"))
    db_session.commit()

    q_repo = SqlAlchemyQuestionRepository(db_session)
    prog_repo = SqlAlchemyQuestionProgressRepository(db_session)

    q1 = Question(owner_id=user.id, node_id=node.id, prompt="P1", expected_answer="R1")
    q2 = Question(owner_id=user.id, node_id=node.id, prompt="P2", expected_answer="R2")
    q_repo.save(q1)
    q_repo.save(q2)
    db_session.commit()

    assert q_repo.get_by_id(q1.id) is not None
    assert len(q_repo.list_by_node(node.id)) == 2
    assert len(q_repo.list_by_owner(user.id)) == 2

    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    prog_repo.initialize_progress_for_questions(user.id, [q1.id, q2.id], now)
    prog_repo.initialize_progress_for_questions(user.id, [], now)
    db_session.commit()

    assert prog_repo.get_by_user_and_question(user.id, q1.id) is not None
    assert prog_repo.get_by_questions(user.id, []) == {}
    assert len(prog_repo.get_by_questions(user.id, [q1.id, q2.id])) == 2
    assert len(prog_repo.list_by_user(user.id)) == 2

    # Move q2 para REVIEW futuro
    p2 = prog_repo.get_by_user_and_question(user.id, q2.id)
    assert p2 is not None
    p2.state = "REVIEW"
    p2.stability = 10.0
    p2.due_at = now + timedelta(days=3)
    prog_repo.save(p2)
    db_session.commit()

    due = prog_repo.get_due_questions(
        user.id, now, now + timedelta(minutes=20), map_id=smap.id, node_id=node.id
    )
    assert len(due) == 1
    assert due[0].question_id == q1.id
    assert due[0].preview_intervals[3]
    assert prog_repo.count_due_questions(user.id, now) == 1
    assert prog_repo.get_next_review_date(user.id, now) is not None

    q_repo.delete(q1.id)
    q_repo.delete(uuid4())
    db_session.commit()
    assert q_repo.get_by_id(q1.id) is None
