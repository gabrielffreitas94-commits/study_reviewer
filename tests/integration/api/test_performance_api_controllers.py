"""Testes de integração REST para Crônicas FSRS Unificadas, Auditoria e Exportação LGPD."""

import json

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import create_user_and_headers


def test_performance_statistics_audit_logs_and_export(
    client: TestClient,
    db_session: Session,
) -> None:
    """Agrega Flashcard + Pergunta Aberta revisados nas estatísticas e exportações CSV/JSON."""
    _, headers = create_user_and_headers(db_session, email="perf_api@example.com")

    deck_id = client.post(
        "/api/v1/decks",
        json={"name": "Baralho Cronista", "description": "FSRS"},
        headers=headers,
    ).json()["id"]
    card_id = client.post(
        "/api/v1/flashcards",
        json={
            "deck_id": deck_id,
            "front_text": "=SUM(1,2)",
            "back_text": "3",
            "tags": ["planilha"],
        },
        headers=headers,
    ).json()["id"]
    assert (
        client.post(
            f"/api/v1/flashcards/{card_id}/review",
            json={"rating": 3},
            headers=headers,
        ).status_code
        == 200
    )

    map_id = client.post(
        "/api/v1/study-maps",
        json={"title": "Mapa Perf", "description": "RPG"},
        headers=headers,
    ).json()["id"]
    node_id = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "Nó Perf", "pos_x": 0.0, "pos_y": 0.0},
        headers=headers,
    ).json()["id"]
    q_id = client.post(
        f"/api/v1/nodes/{node_id}/questions",
        json={"prompt": "O que é FSRS?", "expected_answer": "Free Spaced Repetition Scheduler"},
        headers=headers,
    ).json()["id"]
    assert (
        client.post(
            f"/api/v1/questions/{q_id}/review",
            json={"rating": 4, "student_answer": "FSRS-4.5"},
            headers=headers,
        ).status_code
        == 200
    )

    stats_res = client.get("/api/v1/performance/statistics", headers=headers)
    assert stats_res.status_code == 200
    stats = stats_res.json()
    assert stats["total_reviews_count"] == 2
    assert stats["active_days_count"] == 1
    assert stats["true_retention_rate"] == 100.0
    assert len(stats["forecast_next_7_days"]) == 7
    assert len(stats["collection_performances"]) == 2

    logs_all = client.get("/api/v1/performance/audit-logs?page=1&page_size=10", headers=headers)
    assert logs_all.status_code == 200
    assert logs_all.json()["total_items"] == 2

    logs_fc = client.get("/api/v1/performance/audit-logs?item_type=FLASHCARD", headers=headers)
    assert logs_fc.status_code == 200
    assert logs_fc.json()["total_items"] == 1
    assert logs_fc.json()["items"][0]["item_type"] == "FLASHCARD"

    csv_res = client.get("/api/v1/performance/export?format=csv", headers=headers)
    assert csv_res.status_code == 200
    assert csv_res.headers["x-content-type-options"] == "nosniff"
    assert "'=SUM(1,2)" in csv_res.text

    json_res = client.get("/api/v1/performance/export?format=json", headers=headers)
    assert json_res.status_code == 200
    exported = json.loads(json_res.text)
    assert exported["user"]["email"] == "perf_api@example.com"
    assert len(exported["decks"]) == 1
    assert len(exported["flashcards"]) == 1
    assert len(exported["review_audit_logs"]) == 2
