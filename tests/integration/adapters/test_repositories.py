"""Testes de integração de Deck, Flashcard e UnitOfWork SQLAlchemy."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyDeckRepository,
    SqlAlchemyFlashcardRepository,
    SqlAlchemyUnitOfWork,
    SqlAlchemyUserRepository,
)
from src.domain.entities import Deck, Flashcard, MediaItem, User


def test_deck_flashcard_repositories_and_uow(db_session: Session) -> None:
    """Valida persistência hierárquica de baralhos, cartões multimídia, filtros e UoW."""
    uow = SqlAlchemyUnitOfWork(db_session)
    user = User(google_sub="sub-repo", email="repo@example.com", name="Tester")
    SqlAlchemyUserRepository(db_session).save(user)
    uow.commit()

    deck_repo = SqlAlchemyDeckRepository(db_session)
    fc_repo = SqlAlchemyFlashcardRepository(db_session)

    root = deck_repo.save(Deck(owner_id=user.id, name="Idiomas"))
    child = deck_repo.save(Deck(owner_id=user.id, name="Alemão", parent_id=root.id))
    assert deck_repo.get_by_id(root.id) is not None
    assert len(deck_repo.list_by_owner(user.id)) == 2
    assert set(deck_repo.get_descendant_ids(user.id, root.id)) == {root.id, child.id}
    assert deck_repo.exists_sibling_by_name(user.id, None, "idiomas") is True
    assert deck_repo.exists_sibling_by_name(user.id, None, "idiomas", exclude_id=root.id) is False

    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    media = MediaItem(
        key=f"users/{user.id}/image/img.png",
        media_type="image",
        mime_type="image/png",
        filename="img.png",
        size_bytes=512,
    )
    c1 = Flashcard(
        deck_id=child.id,
        owner_id=user.id,
        front_text="Der Hund",
        back_text="O cachorro",
        front_media=(media,),
        tags=("animais", "substantivo"),
        state="NEW",
        due_at=now,
    )
    c2 = Flashcard(
        deck_id=child.id,
        owner_id=user.id,
        front_text="Die Katze",
        back_text="O gato",
        state="REVIEW",
        stability=12.0,
        difficulty=4.0,
        due_at=now - timedelta(hours=1),
    )
    c3 = Flashcard(
        deck_id=root.id,
        owner_id=user.id,
        front_text="Suspenso",
        back_text="Oculto",
        is_suspended=True,
        due_at=now,
    )
    fc_repo.save(c1)
    fc_repo.save_all([c2, c3])
    uow.commit()

    assert fc_repo.get_by_id(c1.id) is not None
    assert len(fc_repo.list_by_owner(user.id)) == 3
    assert (
        len(fc_repo.list_by_deck_ids(user.id, [child.id], state="NEW", query="Hund", tag="animais"))
        == 1
    )
    assert len(fc_repo.list_by_deck_ids(user.id, [root.id, child.id], suspended=True)) == 1
    assert fc_repo.list_by_deck_ids(user.id, []) == []
    assert fc_repo.get_study_candidates(user.id, [], now) == []

    stats = fc_repo.count_stats_by_deck(user.id, now)
    assert stats[child.id]["new"] == 1
    assert stats[child.id]["review"] == 1
    assert stats[root.id]["suspended"] == 1

    candidates = fc_repo.get_study_candidates(
        user.id, [root.id, child.id], now + timedelta(minutes=20)
    )
    assert {c.id for c in candidates} == {c1.id, c2.id}

    fc_repo.delete(c2.id)
    fc_repo.delete(uuid4())
    deck_repo.delete(root.id)
    deck_repo.delete(uuid4())
    uow.rollback()
