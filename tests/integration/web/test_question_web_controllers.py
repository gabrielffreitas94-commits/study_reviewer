"""Testes de integração Web SSR/HTMX para a Fila de Provações Abertas (FSRS-4.5)."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import create_user_and_headers


@pytest.mark.security
def test_questions_web_study_flow_htmx_and_idor(
    client: TestClient,
    db_session: Session,
) -> None:
    """Valida onboarding, revisão HTMX com preview FSRS, Inbox Zero, exclusão e isolamento.

    Vulnerabilidade prevenida: IDOR em revisão ou exclusão de questões abertas via rotas SSR/HTMX.
    Garantia de segurança: Usuário diferente recebe 403 Forbidden e revisão fora do prazo dá 400.
    """
    _, headers = create_user_and_headers(db_session, email="q_web_alice@example.com")
    _, attacker_headers = create_user_and_headers(db_session, email="q_web_bob@example.com")

    onboarding = client.get("/questions/study", headers=headers)
    assert onboarding.status_code == 200
    assert "Nenhuma Provação Aberta Cadastrada" in onboarding.text

    map_id = client.post(
        "/api/v1/study-maps",
        json={"title": "Mapa Web Q", "description": "Questões"},
        headers=headers,
    ).json()["id"]
    node_id = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "Nó Web Q", "pos_x": 0.0, "pos_y": 0.0},
        headers=headers,
    ).json()["id"]

    q1_id = client.post(
        f"/api/v1/nodes/{node_id}/questions",
        json={"prompt": "Provação 1", "expected_answer": "Gabarito 1"},
        headers=headers,
    ).json()["id"]
    q2_id = client.post(
        f"/api/v1/nodes/{node_id}/questions",
        json={"prompt": "Provação 2", "expected_answer": "Gabarito 2"},
        headers=headers,
    ).json()["id"]

    study_page = client.get(f"/questions/study?map_id={map_id}&node_id={node_id}", headers=headers)
    assert study_page.status_code == 200
    assert "Provação 1" in study_page.text

    rev1 = client.post(
        f"/questions/{q1_id}/review",
        data={
            "rating": "4",
            "student_answer": "Resposta 1",
            "evaluation_mode": "MANUAL",
            "map_id": map_id,
            "node_id": node_id,
        },
        headers=headers,
    )
    assert rev1.status_code == 200
    assert "Próxima revisão em" in rev1.text
    assert "Provação 2" in rev1.text

    rev2 = client.post(
        f"/questions/{q2_id}/review",
        data={"rating": "4", "student_answer": "Resposta 2"},
        headers=headers,
    )
    assert rev2.status_code == 200
    assert "Todas as Provações Concluídas!" in rev2.text

    not_due = client.post(
        f"/questions/{q2_id}/review",
        data={"rating": "3", "student_answer": "Spam"},
        headers=headers,
    )
    assert not_due.status_code == 400

    assert (
        client.post(
            f"/questions/{uuid4()}/review",
            data={"rating": "3"},
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/questions/{q1_id}/review",
            data={"rating": "3"},
            headers=attacker_headers,
        ).status_code
        == 403
    )

    assert client.delete(f"/questions/{q1_id}", headers=attacker_headers).status_code == 403
    assert client.delete(f"/questions/{uuid4()}", headers=headers).status_code == 404
    assert client.delete(f"/questions/{q1_id}", headers=headers).status_code == 200
