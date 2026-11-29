"""Testes de integração Web SSR e HTMX do sistema de Flashcards estilo Anki."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyDeckRepository,
    SqlAlchemyFlashcardRepository,
)
from src.domain.entities import Deck, Flashcard
from tests.integration.conftest import create_user_and_headers


def test_flashcard_web_pages_and_htmx_study_flow(
    client: TestClient,
    db_session: Session,
) -> None:
    """Valida páginas /flashcards, /new, /study, partial review/undo/suspend/quick-edit e browser."""
    user, headers = create_user_and_headers(db_session)

    # 1. Hub vazio e criação via POST form
    assert client.get("/flashcards", headers=headers).status_code == 200
    res_create = client.post(
        "/flashcards/decks",
        headers=headers,
        data={"name": "Ciências::Biologia", "new_cards_per_day": 10},
        follow_redirects=False,
    )
    assert res_create.status_code == 303

    decks = SqlAlchemyDeckRepository(db_session).list_by_owner(user.id)
    bio_deck = next(d for d in decks if d.name == "Biologia")
    fc = SqlAlchemyFlashcardRepository(db_session).save(
        Flashcard(
            deck_id=bio_deck.id,
            owner_id=user.id,
            front_text="Mitose",
            back_text="Divisão equacional",
        )
    )
    fc2 = SqlAlchemyFlashcardRepository(db_session).save(
        Flashcard(
            deck_id=bio_deck.id,
            owner_id=user.id,
            front_text="Meiose",
            back_text="Divisão reducional",
        )
    )
    db_session.commit()

    # 2. Estúdio e Sessão
    assert client.get("/flashcards/new", headers=headers).status_code == 200
    study_page = client.get(f"/flashcards/decks/{bio_deck.id}/study", headers=headers)
    assert study_page.status_code == 200
    assert "Mitose" in study_page.text

    partial = client.get(f"/flashcards/decks/{bio_deck.id}/study/card", headers=headers)
    assert partial.status_code == 200

    # 3. Quick-edit inline HTMX
    qe = client.post(
        f"/flashcards/decks/{bio_deck.id}/cards/{fc.id}/quick-edit",
        headers=headers,
        data={
            "front_text": "Mitose Celular",
            "back_text": "2 células 2n",
            "tags_raw": "bio celula",
        },
    )
    assert qe.status_code == 200
    assert "Mitose Celular" in qe.text

    # 4. Review HTMX -> Undo HTMX -> Suspend HTMX
    rev = client.post(
        f"/flashcards/decks/{bio_deck.id}/study/review",
        headers=headers,
        data={"flashcard_id": str(fc.id), "rating": 4},
    )
    assert rev.status_code == 200
    assert "Meiose" in rev.text

    undo = client.post(f"/flashcards/decks/{bio_deck.id}/study/undo", headers=headers)
    assert undo.status_code == 200
    assert "desfeita" in undo.text

    susp = client.post(f"/flashcards/decks/{bio_deck.id}/cards/{fc2.id}/suspend", headers=headers)
    assert susp.status_code == 200

    # 5. Browser com filtros
    browser = client.get(
        f"/flashcards/decks/{bio_deck.id}/cards?state=NEW&suspended=false&q=Mitose",
        headers=headers,
    )
    assert browser.status_code == 200
    assert "Mitose Celular" in browser.text

    browser_susp = client.get(
        f"/flashcards/decks/{bio_deck.id}/cards?suspended=true",
        headers=headers,
    )
    assert browser_susp.status_code == 200
    assert "Meiose" in browser_susp.text
    _ = Deck
