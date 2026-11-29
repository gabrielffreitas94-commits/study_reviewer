"""Testes de integração REST para Baralhos, Flashcards FSRS-4.5, Undo e .apkg."""

import io
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import create_user_and_headers


def _make_sample_apkg() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        db_file = Path(tmp) / "col.sqlite"
        conn = sqlite3.connect(str(db_file))
        conn.execute("CREATE TABLE col (decks TEXT)")
        conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, flds TEXT, tags TEXT)")
        conn.execute(
            "CREATE TABLE cards (id INTEGER PRIMARY KEY, nid INTEGER, did INTEGER, ord INTEGER)"
        )
        conn.execute("INSERT INTO col VALUES (?)", (json.dumps({"1": {"name": "Anki::Deck"}}),))
        conn.execute("INSERT INTO notes VALUES (1, ?, 'anki')", ("Front APKG\x1fBack APKG",))
        conn.execute("INSERT INTO cards VALUES (1, 1, 1, 0)")
        conn.commit()
        conn.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("collection.anki2", db_file.read_bytes())
        return buf.getvalue()


def test_decks_flashcards_review_undo_and_apkg_api(
    client: TestClient,
    db_session: Session,
) -> None:
    """Testa fluxo REST completo: Baralhos, Cartões, Fila FSRS, Revisão, Undo e .apkg."""
    _, headers = create_user_and_headers(db_session)
    _, other_headers = create_user_and_headers(db_session)

    # Criar e atualizar baralhos
    d_res = client.post("/api/v1/decks", headers=headers, json={"name": "Tech::Backend"})
    assert d_res.status_code == 201
    deck_id = d_res.json()["id"]

    tree_res = client.get("/api/v1/decks/tree", headers=headers)
    assert tree_res.status_code == 200
    assert tree_res.json()[0]["name"] == "Tech"

    upd_deck = client.patch(
        f"/api/v1/decks/{deck_id}",
        headers=headers,
        json={"name": "APIs", "desired_retention": 0.91},
    )
    assert upd_deck.status_code == 200
    assert upd_deck.json()["name"] == "APIs"

    # Criar flashcard individual + batch
    fc_res = client.post(
        "/api/v1/flashcards",
        headers=headers,
        json={
            "deck_id": deck_id,
            "front_text": "REST",
            "back_text": "Transferência de Estado Representacional",
            "tags": ["http", "arch"],
        },
    )
    assert fc_res.status_code == 201
    fc_id = fc_res.json()["id"]

    batch = client.post(
        "/api/v1/flashcards/batch",
        headers=headers,
        json={"deck_id": deck_id, "csv_text": "GET;Leitura segura;http\nPOST;Criação;http"},
    )
    assert batch.status_code == 201
    assert batch.json()["created_count"] == 2

    # Browser & Get & Edit
    cards_list = client.get(f"/api/v1/decks/{deck_id}/cards", headers=headers)
    assert cards_list.status_code == 200
    assert len(cards_list.json()) == 3

    assert client.get(f"/api/v1/flashcards/{fc_id}", headers=headers).status_code == 200
    assert client.get(f"/api/v1/flashcards/{fc_id}", headers=other_headers).status_code == 403

    patch_fc = client.patch(
        f"/api/v1/flashcards/{fc_id}",
        headers=headers,
        json={"front_text": "RESTful", "back_text": "Arquitetura web", "tags": ["web"]},
    )
    assert patch_fc.status_code == 200
    assert patch_fc.json()["front_text"] == "RESTful"

    # Study next -> Review -> Undo -> Suspend -> Delete
    nxt = client.get(f"/api/v1/decks/{deck_id}/study/next", headers=headers)
    assert nxt.status_code == 200
    target_id = nxt.json()["card"]["id"]

    rev = client.post(
        f"/api/v1/flashcards/{target_id}/review",
        headers=headers,
        json={"rating": 4},
    )
    assert rev.status_code == 200
    assert rev.json()["state_after"] == "REVIEW"

    undo = client.post(f"/api/v1/flashcards/undo?deck_id={deck_id}", headers=headers)
    assert undo.status_code == 200
    assert undo.json()["restored_state"] == "NEW"

    # Undo sem revisões restantes -> 400
    assert (
        client.post(f"/api/v1/flashcards/undo?deck_id={deck_id}", headers=headers).status_code
        == 400
    )

    susp = client.post(
        f"/api/v1/flashcards/{fc_id}/suspend", headers=headers, json={"suspended": True}
    )
    assert susp.status_code == 200
    assert susp.json()["is_suspended"] is True

    # Importar .apkg
    imp = client.post(
        "/api/v1/decks/import-apkg",
        headers=headers,
        files={"file": ("sample.apkg", _make_sample_apkg(), "application/zip")},
    )
    assert imp.status_code == 201
    assert imp.json()["cards_imported"] == 1

    bad_ext = client.post(
        "/api/v1/decks/import-apkg",
        headers=headers,
        files={"file": ("not_apkg.zip", b"123", "application/zip")},
    )
    assert bad_ext.status_code == 400

    assert client.delete(f"/api/v1/flashcards/{fc_id}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/decks/{deck_id}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/decks/{uuid4()}/cards", headers=headers).status_code == 404
