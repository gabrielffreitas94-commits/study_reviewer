"""Testes de integração REST para Perguntas Abertas FSRS-4.5 vinculadas a Nós RPG."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import create_user_and_headers


def _setup_node(client: TestClient, headers: dict[str, str]) -> tuple[str, str]:
    map_res = client.post(
        "/api/v1/study-maps",
        json={"title": "Biologia Celular", "description": "Organelas"},
        headers=headers,
    )
    assert map_res.status_code == 201
    map_id = map_res.json()["id"]

    node_res = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "Mitocôndria", "pos_x": 0.0, "pos_y": 0.0},
        headers=headers,
    )
    assert node_res.status_code == 201
    return map_id, node_res.json()["id"]


def test_questions_crud_due_queue_and_fsrs_review_anti_exploit(
    client: TestClient,
    db_session: Session,
) -> None:
    """Valida ciclo CRUD, fila FSRS ordenada, preview 4 botões e bloqueio not-due."""
    _, headers = create_user_and_headers(db_session, email="q_owner@example.com")
    map_id, node_id = _setup_node(client, headers)

    created = client.post(
        f"/api/v1/nodes/{node_id}/questions",
        json={
            "prompt": "Qual é a principal função da ATP sintase?",
            "expected_answer": "Sintetizar ATP usando o gradiente eletroquímico de prótons.",
        },
        headers=headers,
    )
    assert created.status_code == 201
    q_id = created.json()["id"]
    assert created.json()["node_id"] == node_id

    listed = client.get(f"/api/v1/nodes/{node_id}/questions", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    fetched = client.get(f"/api/v1/questions/{q_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == q_id

    updated = client.put(
        f"/api/v1/questions/{q_id}",
        json={
            "prompt": "O que faz a ATP sintase na crista mitocondrial?",
            "expected_answer": "Fosforila ADP em ATP.",
        },
        headers=headers,
    )
    assert updated.status_code == 200
    assert "crista mitocondrial" in updated.json()["prompt"]

    bad_update = client.put(
        f"/api/v1/questions/{q_id}",
        json={"prompt": "   ", "expected_answer": "abc"},
        headers=headers,
    )
    assert bad_update.status_code == 400

    bad_create = client.post(
        f"/api/v1/nodes/{node_id}/questions",
        json={"prompt": "   ", "expected_answer": "abc"},
        headers=headers,
    )
    assert bad_create.status_code == 400

    due_res = client.get(
        f"/api/v1/questions/due?map_id={map_id}&node_id={node_id}", headers=headers
    )
    assert due_res.status_code == 200
    due_body = due_res.json()
    assert due_body["count"] == 1
    assert set(due_body["items"][0]["preview_intervals"].keys()) == {"1", "2", "3", "4"}

    review_res = client.post(
        f"/api/v1/questions/{q_id}/review",
        json={"rating": 4, "student_answer": "Produz ATP", "evaluation_mode": "MANUAL"},
        headers=headers,
    )
    assert review_res.status_code == 200
    rev = review_res.json()
    assert rev["new_state"] == "REVIEW"
    assert rev["new_stability"] > 0

    exploit_res = client.post(
        f"/api/v1/questions/{q_id}/review",
        json={"rating": 4, "student_answer": "Spam XP"},
        headers=headers,
    )
    assert exploit_res.status_code == 400

    del_res = client.delete(f"/api/v1/questions/{q_id}", headers=headers)
    assert del_res.status_code == 204
    assert client.get(f"/api/v1/questions/{q_id}", headers=headers).status_code == 404


@pytest.mark.security
def test_questions_cross_user_idor_and_404_routes(
    client: TestClient,
    db_session: Session,
) -> None:
    """Garante isolamento estrito entre usuários em todos os endpoints de questões.

    Vulnerabilidade prevenida: Acesso, edição, revisão ou exclusão de questões alheias via UUID.
    Garantia de segurança: Usuário diferente recebe 403 Forbidden e UUID inexistente recebe 404.
    """
    _, owner_headers = create_user_and_headers(db_session, email="q_alice@example.com")
    _, attacker_headers = create_user_and_headers(db_session, email="q_bob@example.com")
    _, node_id = _setup_node(client, owner_headers)

    q_id = client.post(
        f"/api/v1/nodes/{node_id}/questions",
        json={"prompt": "Pergunta A", "expected_answer": "Resposta A"},
        headers=owner_headers,
    ).json()["id"]

    assert (
        client.post(
            f"/api/v1/nodes/{node_id}/questions",
            json={"prompt": "Invasão", "expected_answer": "x"},
            headers=attacker_headers,
        ).status_code
        == 403
    )
    assert (
        client.get(f"/api/v1/nodes/{node_id}/questions", headers=attacker_headers).status_code
        == 403
    )
    assert client.get(f"/api/v1/questions/{q_id}", headers=attacker_headers).status_code == 403
    assert (
        client.put(
            f"/api/v1/questions/{q_id}",
            json={"prompt": "X", "expected_answer": "Y"},
            headers=attacker_headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/questions/{q_id}/review",
            json={"rating": 3},
            headers=attacker_headers,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/questions/{q_id}", headers=attacker_headers).status_code == 403

    missing = uuid4()
    assert (
        client.post(
            f"/api/v1/nodes/{missing}/questions",
            json={"prompt": "X", "expected_answer": "Y"},
            headers=owner_headers,
        ).status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/nodes/{missing}/questions", headers=owner_headers).status_code == 404
    )
    assert (
        client.put(
            f"/api/v1/questions/{missing}",
            json={"prompt": "X", "expected_answer": "Y"},
            headers=owner_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/questions/{missing}/review",
            json={"rating": 3},
            headers=owner_headers,
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/questions/{missing}", headers=owner_headers).status_code == 404
