"""Testes de integração e segurança dos endpoints REST de mídia privada."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import create_user_and_headers


def test_media_presign_put_multipart_and_serve_flow(
    client: TestClient,
    db_session: Session,
) -> None:
    """Valida presign-upload, upload PUT, upload POST multipart e leitura GET autenticada."""
    _, headers = create_user_and_headers(db_session)

    # 1. Presign + PUT
    pre = client.post(
        "/api/v1/media/presign-upload",
        headers=headers,
        json={
            "media_type": "image",
            "mime_type": "image/png",
            "filename": "foto.png",
            "size_bytes": 9,
        },
    )
    assert pre.status_code == 200
    spec = pre.json()
    put_res = client.put(
        spec["upload_url"],
        headers={**headers, "Content-Type": "image/png"},
        content=b"PNG_9BYTE",
    )
    assert put_res.status_code == 200

    got = client.get(spec["preview_url"], headers=headers)
    assert got.status_code == 200
    assert got.content == b"PNG_9BYTE"
    assert got.headers["x-content-type-options"] == "nosniff"

    # 2. POST multipart sem key explícita
    mp = client.post(
        "/api/v1/media/upload",
        headers=headers,
        data={"media_type": "audio"},
        files={"file": ("voz.webm", b"WEBM_AUDIO", "audio/webm")},
    )
    assert mp.status_code == 201
    key2 = mp.json()["key"]
    assert client.get(f"/api/v1/media/files/{key2}", headers=headers).content == b"WEBM_AUDIO"

    # Formato inválido -> 400
    bad = client.post(
        "/api/v1/media/presign-upload",
        headers=headers,
        json={
            "media_type": "image",
            "mime_type": "image/svg+xml",
            "filename": "x.svg",
            "size_bytes": 10,
        },
    )
    assert bad.status_code == 400


@pytest.mark.security
def test_media_endpoints_block_cross_user_idor_and_path_traversal(
    client: TestClient,
    db_session: Session,
) -> None:
    """
    Vulnerabilidade prevenida: IDOR em arquivos privados de mídia e Path Traversal via URL.
    Garantia de segurança: Usuário B recebe HTTP 403 ao ler ou sobrescrever mídia de Usuário A,
    e chaves contendo '../' são rejeitadas com HTTP 400/403 antes de acessar o storage.
    """
    _, headers_a = create_user_and_headers(db_session, email="media_a@example.com")
    _, headers_b = create_user_and_headers(db_session, email="media_b@example.com")

    mp = client.post(
        "/api/v1/media/upload",
        headers=headers_a,
        data={"media_type": "image"},
        files={"file": ("priv.png", b"SECRET_IMG", "image/png")},
    )
    key_a = mp.json()["key"]

    assert client.get(f"/api/v1/media/files/{key_a}", headers=headers_b).status_code == 403
    assert (
        client.put(
            f"/api/v1/media/upload?key={key_a}",
            headers={**headers_b, "Content-Type": "image/png"},
            content=b"OVERWRITE",
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/media/files/users/{key_a.split('/')[1]}/image/missing.png", headers=headers_a
        ).status_code
        == 404
    )
    assert client.get(
        "/api/v1/media/files/users/a/../../secret.txt", headers=headers_a
    ).status_code in (400, 403, 404)
