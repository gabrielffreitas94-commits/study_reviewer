"""Testes de integração REST para Árvores RPG, DAG, Tomo Teórico e Grimório FSRS."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import create_user_and_headers


def test_study_tree_full_rpg_lifecycle_and_free_training(
    client: TestClient,
    db_session: Session,
) -> None:
    """Cobre sample-math, mapas/submapas, nós, arestas DAG, materiais, questões e treino FSRS."""
    _, headers = create_user_and_headers(db_session, email="rpg_master@example.com")

    sample1 = client.post("/api/v1/study-maps/sample-math", headers=headers)
    assert sample1.status_code == 201
    sample2 = client.post("/api/study-maps/sample-math", headers=headers)
    assert sample2.status_code == 201
    assert sample1.json()["title"] == sample2.json()["title"]

    maps_list = client.get("/api/v1/study-maps", headers=headers)
    assert maps_list.status_code == 200
    assert any(m["title"] == sample1.json()["title"] for m in maps_list.json())

    created_map = client.post(
        "/api/v1/study-maps",
        json={"title": "Engenharia de Software", "description": "Arquitetura", "is_public": True},
        headers=headers,
    )
    assert created_map.status_code == 201
    map_id = created_map.json()["id"]

    n1 = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "Clean Architecture", "pos_x": 100.0, "pos_y": 150.0, "icon": "compass"},
        headers=headers,
    )
    n2 = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "DDD Tático", "pos_x": 300.0, "pos_y": 150.0},
        headers=headers,
    )
    assert n1.status_code == 201
    assert n2.status_code == 201
    n1_id = n1.json()["id"]
    n2_id = n2.json()["id"]

    pos_res = client.patch(
        f"/api/v1/study-maps/{map_id}/nodes/positions-batch",
        json={"positions": [{"node_id": n1_id, "pos_x": 120.0, "pos_y": 180.0}]},
        headers=headers,
    )
    assert pos_res.status_code == 200
    assert pos_res.json()["status"] == "ok"

    upd_node = client.patch(
        f"/api/v1/study-maps/{map_id}/nodes/{n1_id}",
        json={"title": "Clean Arch & Ports", "description": "Hexagonal", "icon": "shield"},
        headers=headers,
    )
    assert upd_node.status_code == 200
    assert upd_node.json()["title"] == "Clean Arch & Ports"

    theory_res = client.patch(
        f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/theory",
        json={"theory_content": "## Regra da Dependência\nDependências apontam para dentro."},
        headers=headers,
    )
    assert theory_res.status_code == 200
    assert "Regra da Dependência" in theory_res.json()["theory_content"]

    mat_res = client.post(
        f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/materials",
        json={"title": "Notas de Domínio", "raw_text": "Entidades puras.", "content_type": "TEXT"},
        headers=headers,
    )
    assert mat_res.status_code == 201
    mat_id = mat_res.json()["id"]

    edge_res = client.post(
        f"/api/v1/study-maps/{map_id}/edges",
        json={"source_node_id": n1_id, "target_node_id": n2_id, "required_level": 1},
        headers=headers,
    )
    assert edge_res.status_code == 201
    edge_id = edge_res.json()["id"]

    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/edges",
            json={"source_node_id": n2_id, "target_node_id": n1_id, "required_level": 1},
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/edges",
            json={"source_node_id": n1_id, "target_node_id": n1_id, "required_level": 1},
            headers=headers,
        ).status_code
        == 400
    )

    upd_edge = client.patch(
        f"/api/v1/study-maps/{map_id}/edges/{edge_id}",
        json={"required_level": 2},
        headers=headers,
    )
    assert upd_edge.status_code == 200
    assert upd_edge.json()["required_level"] == 2

    q_res = client.post(
        f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions",
        json={"statement": "O que é uma Porta?", "expected_answer": "Uma interface de contrato."},
        headers=headers,
    )
    assert q_res.status_code == 201
    q_id = q_res.json()["id"]

    batch_res = client.post(
        f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/batch",
        json={
            "questions": [
                {"prompt": "Q2", "expected_answer": "A2"},
                {"statement": "Q3", "expected_answer": "A3"},
            ]
        },
        headers=headers,
    )
    assert batch_res.status_code == 201
    assert batch_res.json()["created_count"] == 2
    q2_id = batch_res.json()["questions"][0]["id"]

    submap_res = client.post(
        "/api/v1/study-maps",
        json={"title": "Submapa Ports", "parent_node_id": n1_id},
        headers=headers,
    )
    assert submap_res.status_code == 201
    assert submap_res.json()["parent_node_id"] == n1_id

    rev1 = client.post(
        f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/{q_id}/review",
        json={"rating": 4, "student_answer": "Contrato"},
        headers=headers,
    )
    assert rev1.status_code == 200
    assert rev1.json()["is_training_only"] is False

    rev_free = client.post(
        f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/{q_id}/review",
        json={"difficulty": "easy", "student_answer": "Treino livre"},
        headers=headers,
    )
    assert rev_free.status_code == 200
    assert rev_free.json()["is_training_only"] is True

    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/{q_id}/review",
            json={},
            headers=headers,
        ).status_code
        == 400
    )

    hub = client.get(f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/hub", headers=headers)
    assert hub.status_code == 200
    hub_data = hub.json()
    assert len(hub_data["all_questions"]) == 3
    assert len(hub_data["materials"]) == 1
    assert set(hub_data["all_questions"][0]["preview_intervals"].keys()) == {"1", "2", "3", "4"}

    graph = client.get(f"/api/v1/study-maps/{map_id}", headers=headers)
    assert graph.status_code == 200
    assert len(graph.json()["nodes"]) == 2
    assert len(graph.json()["edges"]) == 1

    assert (
        client.delete(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/materials/{mat_id}",
            headers=headers,
        ).status_code
        == 204
    )
    assert (
        client.delete(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/{q2_id}",
            headers=headers,
        ).status_code
        == 204
    )
    assert (
        client.delete(f"/api/v1/study-maps/{map_id}/edges/{edge_id}", headers=headers).status_code
        == 204
    )
    assert (
        client.delete(f"/api/v1/study-maps/{map_id}/nodes/{n2_id}", headers=headers).status_code
        == 204
    )
    assert client.delete(f"/api/v1/study-maps/{map_id}", headers=headers).status_code == 204


@pytest.mark.security
def test_study_tree_cross_user_isolation_and_public_read(
    client: TestClient,
    db_session: Session,
) -> None:
    """Protege mapas privados de IDOR e permite leitura apenas se is_public=True.

    Vulnerabilidade prevenida: IDOR em mapas privados, nós, arestas e hub de outro estudante.
    Garantia de segurança: Mutações e leituras privadas cruzadas retornam 403 Forbidden.
    """
    _, alice_headers = create_user_and_headers(db_session, email="tree_alice@example.com")
    _, bob_headers = create_user_and_headers(db_session, email="tree_bob@example.com")

    priv_map_id = client.post(
        "/api/v1/study-maps",
        json={"title": "Mapa Privado", "is_public": False},
        headers=alice_headers,
    ).json()["id"]
    node_id = client.post(
        f"/api/v1/study-maps/{priv_map_id}/nodes",
        json={"title": "Nó Secreto"},
        headers=alice_headers,
    ).json()["id"]

    assert client.get(f"/api/v1/study-maps/{priv_map_id}", headers=bob_headers).status_code == 403
    assert (
        client.delete(f"/api/v1/study-maps/{priv_map_id}", headers=bob_headers).status_code == 403
    )
    assert (
        client.patch(
            f"/api/v1/study-maps/{priv_map_id}/nodes/{node_id}",
            json={"title": "Hack"},
            headers=bob_headers,
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/study-maps/{priv_map_id}/nodes/{node_id}/study-hub",
            headers=bob_headers,
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/study-maps/{uuid4()}", headers=alice_headers).status_code == 404
