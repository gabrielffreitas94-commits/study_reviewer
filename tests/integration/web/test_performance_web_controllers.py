"""Testes de integração Web SSR/HTMX para Crônicas FSRS, Auditoria e Exportação CSV/JSON."""

import json

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import create_user_and_headers


def test_performance_web_pages_htmx_and_exports(
    client: TestClient,
    db_session: Session,
) -> None:
    """Valida renderização SSR/HTMX das Crônicas FSRS e downloads LGPD seguros."""
    _, headers = create_user_and_headers(db_session, email="perf_web@example.com")

    deck_id = client.post(
        "/api/v1/decks",
        json={"name": "Baralho Web", "description": "FSRS"},
        headers=headers,
    ).json()["id"]
    card_id = client.post(
        "/api/v1/flashcards",
        json={
            "deck_id": deck_id,
            "front_text": "=CMD()",
            "back_text": "Safe",
            "tags": ["seguranca"],
        },
        headers=headers,
    ).json()["id"]
    assert (
        client.post(
            f"/api/v1/flashcards/{card_id}/review",
            json={"rating": 4},
            headers=headers,
        ).status_code
        == 200
    )

    map_id = client.post(
        "/api/v1/study-maps",
        json={"title": "Mapa Crônicas", "description": "Histórico"},
        headers=headers,
    ).json()["id"]
    node_id = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "Nó Crônicas"},
        headers=headers,
    ).json()["id"]
    q_id = client.post(
        f"/api/v1/nodes/{node_id}/questions",
        json={"prompt": "Questão Web", "expected_answer": "Gabarito"},
        headers=headers,
    ).json()["id"]
    assert (
        client.post(
            f"/api/v1/questions/{q_id}/review",
            json={"rating": 3, "student_answer": "Ok"},
            headers=headers,
        ).status_code
        == 200
    )

    page = client.get("/performance", headers=headers)
    assert page.status_code == 200
    assert "Baralho Web" in page.text or "Flashcard" in page.text

    filtered = client.get("/performance?item_type=FLASHCARD", headers=headers)
    assert filtered.status_code == 200

    partial = client.get("/performance/audit-logs?item_type=FLASHCARD", headers=headers)
    assert partial.status_code == 200

    csv_export = client.get("/performance/export?format=csv", headers=headers)
    assert csv_export.status_code == 200
    assert csv_export.headers["x-content-type-options"] == "nosniff"
    assert "'=CMD()" in csv_export.text

    json_export = client.get("/performance/export?format=json", headers=headers)
    assert json_export.status_code == 200
    parsed = json.loads(json_export.text)
    assert parsed["user"]["email"] == "perf_web@example.com"
    assert len(parsed["review_audit_logs"]) == 2

    invalid_export = client.get("/performance/export?format=xml", headers=headers)
    assert invalid_export.status_code == 400
