"""Testes de integração REST para Materiais Didáticos locais vinculados a Nós RPG."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.domain.services import DocumentTextExtractorService
from tests.integration.conftest import create_user_and_headers


def _create_map_and_node(client: TestClient, headers: dict[str, str]) -> tuple[str, str]:
    map_res = client.post(
        "/api/v1/study-maps",
        json={"title": "Códice de Física", "description": "Mecânica"},
        headers=headers,
    )
    assert map_res.status_code == 201
    map_id = map_res.json()["id"]

    node_res = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "Leis de Newton", "pos_x": 10.0, "pos_y": 20.0},
        headers=headers,
    )
    assert node_res.status_code == 201
    return map_id, node_res.json()["id"]


def test_knowledge_crud_and_local_file_extraction(
    client: TestClient,
    db_session: Session,
) -> None:
    """Fluxo completo de ingestão local, extração TXT/MD e exclusão sem IAs."""
    _, headers = create_user_and_headers(db_session, email="kn_owner@example.com")
    _, node_id = _create_map_and_node(client, headers)

    extract_ok = client.post(
        "/api/v1/knowledge/extract-file",
        files={"file": ("resumo.md", b"# Leis de Newton\nF = m * a", "text/markdown")},
        headers=headers,
    )
    assert extract_ok.status_code == 200
    ext_data = extract_ok.json()
    assert ext_data["filename"] == "resumo.md"
    assert ext_data["content_type"] == "MD"
    assert "Leis de Newton" in ext_data["extracted_text"]

    extract_bad_ext = client.post(
        "/api/v1/knowledge/extract-file",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
        headers=headers,
    )
    assert extract_bad_ext.status_code == 400

    oversized = b"x" * (DocumentTextExtractorService.MAX_FILE_SIZE_BYTES + 10)
    extract_large = client.post(
        "/api/v1/knowledge/extract-file",
        files={"file": ("enorme.txt", oversized, "text/plain")},
        headers=headers,
    )
    assert extract_large.status_code == 413

    create_res = client.post(
        "/api/v1/knowledge",
        json={
            "node_id": node_id,
            "title": "Resumo Dinâmica",
            "content": ext_data["extracted_text"],
            "content_type": "MARKDOWN",
        },
        headers=headers,
    )
    assert create_res.status_code == 201
    source_id = create_res.json()["id"]
    assert create_res.json()["node_id"] == node_id

    create_empty = client.post(
        "/api/v1/knowledge",
        json={"node_id": node_id, "title": "Vazio", "content": "   ", "content_type": "TEXT"},
        headers=headers,
    )
    assert create_empty.status_code == 400

    list_res = client.get(f"/api/v1/nodes/{node_id}/knowledge", headers=headers)
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1
    assert list_res.json()[0]["id"] == source_id

    del_res = client.delete(f"/api/v1/knowledge/{source_id}", headers=headers)
    assert del_res.status_code == 204
    assert client.delete(f"/api/v1/knowledge/{source_id}", headers=headers).status_code == 404


@pytest.mark.security
def test_knowledge_cross_user_isolation_and_not_found(
    client: TestClient,
    db_session: Session,
) -> None:
    """Impede IDOR em leitura, criação e exclusão de materiais de outro usuário.

    Vulnerabilidade prevenida: IDOR em materiais didáticos vinculados a Nós de terceiros.
    Garantia de segurança: Tentativas cruzadas retornam 403 Forbidden e inexistentes retornam 404.
    """
    _, owner_headers = create_user_and_headers(db_session, email="kn_alice@example.com")
    _, attacker_headers = create_user_and_headers(db_session, email="kn_bob@example.com")
    _, node_id = _create_map_and_node(client, owner_headers)

    src = client.post(
        "/api/v1/knowledge",
        json={
            "node_id": node_id,
            "title": "Segredo",
            "content": "Conteúdo privado do nó.",
            "content_type": "TEXT",
        },
        headers=owner_headers,
    )
    assert src.status_code == 201
    source_id = src.json()["id"]

    assert (
        client.post(
            "/api/v1/knowledge",
            json={"node_id": node_id, "title": "Invasão", "content": "x", "content_type": "TEXT"},
            headers=attacker_headers,
        ).status_code
        == 403
    )
    assert (
        client.get(f"/api/v1/nodes/{node_id}/knowledge", headers=attacker_headers).status_code
        == 403
    )
    assert (
        client.delete(f"/api/v1/knowledge/{source_id}", headers=attacker_headers).status_code == 403
    )

    missing_id = uuid4()
    assert (
        client.post(
            "/api/v1/knowledge",
            json={
                "node_id": str(missing_id),
                "title": "Nó",
                "content": "abc",
                "content_type": "TEXT",
            },
            headers=owner_headers,
        ).status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/nodes/{missing_id}/knowledge", headers=owner_headers).status_code
        == 404
    )
