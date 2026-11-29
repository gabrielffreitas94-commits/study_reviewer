"""Testes de integração Web SSR para Árvores RPG, Canvas, Submapas e Grimório do Nó."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import create_user_and_headers


@pytest.mark.security
def test_study_tree_web_pages_submaps_prerequisites_and_idor(
    client: TestClient,
    db_session: Session,
) -> None:
    """Valida listagem raiz, canvas, submapas, nó bloqueado, maestria FSRS e proteção IDOR.

    Vulnerabilidade prevenida: Exposição SSR de canvas ou grimório privado de outro usuário.
    Garantia de segurança: Usuário sem permissão recebe 403 e rotas ausentes retornam 404.
    """
    _, headers = create_user_and_headers(db_session, email="tree_web_alice@example.com")
    _, other_headers = create_user_and_headers(db_session, email="tree_web_bob@example.com")

    map_id = client.post(
        "/api/v1/study-maps",
        json={"title": "Mapa Raiz Arcano", "description": "Principal", "is_public": False},
        headers=headers,
    ).json()["id"]

    n1_id = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "Fundamentos", "pos_x": 50.0, "pos_y": 50.0, "icon": "book"},
        headers=headers,
    ).json()["id"]
    n2_id = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "Especialização", "pos_x": 200.0, "pos_y": 50.0, "icon": "sword"},
        headers=headers,
    ).json()["id"]

    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/edges",
            json={"source_node_id": n1_id, "target_node_id": n2_id, "required_level": 1},
            headers=headers,
        ).status_code
        == 201
    )

    submap_id = client.post(
        "/api/v1/study-maps",
        json={"title": "Submapa Interno", "parent_node_id": n1_id},
        headers=headers,
    ).json()["id"]

    q1_id = client.post(
        f"/api/v1/nodes/{n1_id}/questions",
        json={"prompt": "Questão Base", "expected_answer": "Resposta Base"},
        headers=headers,
    ).json()["id"]

    list_page = client.get("/study-maps", headers=headers)
    assert list_page.status_code == 200
    assert "Mapa Raiz Arcano" in list_page.text
    assert "Submapa Interno" not in list_page.text

    canvas_root = client.get(f"/study-maps/{map_id}/canvas", headers=headers)
    assert canvas_root.status_code == 200
    assert "Mapa Raiz Arcano" in canvas_root.text

    canvas_sub = client.get(f"/study-maps/{submap_id}/canvas", headers=headers)
    assert canvas_sub.status_code == 200
    assert "Submapa Interno" in canvas_sub.text

    locked_grimoire = client.get(f"/study-maps/{map_id}/nodes/{n2_id}", headers=headers)
    assert locked_grimoire.status_code == 200
    assert "Bloqueado" in locked_grimoire.text
    assert "Fundamentos" in locked_grimoire.text

    assert (
        client.post(
            f"/api/v1/questions/{q1_id}/review",
            json={"rating": 4, "student_answer": "Resposta Base"},
            headers=headers,
        ).status_code
        == 200
    )

    n1_grimoire = client.get(f"/study-maps/{map_id}/nodes/{n1_id}", headers=headers)
    assert n1_grimoire.status_code == 200
    assert "Questão Base" in n1_grimoire.text

    assert client.get(f"/study-maps/{map_id}/canvas", headers=other_headers).status_code == 403
    assert (
        client.get(f"/study-maps/{map_id}/nodes/{n1_id}", headers=other_headers).status_code == 403
    )

    missing_map = uuid4()
    missing_node = uuid4()
    assert client.get(f"/study-maps/{missing_map}/canvas", headers=headers).status_code == 404
    assert (
        client.get(f"/study-maps/{missing_map}/nodes/{n1_id}", headers=headers).status_code == 404
    )
    assert (
        client.get(f"/study-maps/{map_id}/nodes/{missing_node}", headers=headers).status_code == 404
    )
