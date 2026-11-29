"""Testes de integração para bordas HTTP, dependências OAuth/HTMX, repositórios e handlers REST."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.adapters.api.auth_controllers import delete_account_api
from src.adapters.api.performance_controllers import export_user_data_api
from src.adapters.persistence.repositories import (
    SqlAlchemyDeckRepository,
    SqlAlchemyFlashcardRepository,
    SqlAlchemyKnowledgeSourceRepository,
    SqlAlchemyQuestionProgressRepository,
    SqlAlchemyQuestionRepository,
    SqlAlchemyReviewAuditRepository,
    SqlAlchemyStudyEdgeRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
)
from src.domain.entities import (
    Deck,
    Flashcard,
    KnowledgeSource,
    Question,
    StudyEdge,
    StudyMap,
    StudyNode,
    User,
    UserQuestionProgress,
)
from src.domain.exceptions import UnauthorizedError
from src.infrastructure.config import settings
from src.infrastructure.security.dependencies import get_google_client
from tests.integration.conftest import StubGoogleClient, create_user_and_headers


def test_security_dependencies_web_and_htmx_redirects(client: TestClient) -> None:
    """Cobre redirecionamento 303 Web e header HX-Redirect 401 para HTMX não autenticado."""
    web_res = client.get("/flashcards?view=hub", follow_redirects=False)
    assert web_res.status_code == 303
    assert web_res.headers["location"].startswith("/auth/login?next=")

    htmx_res = client.get(
        "/flashcards",
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )
    assert htmx_res.status_code == 401
    assert htmx_res.headers["hx-redirect"].startswith("/auth/login?next=")


def test_repositories_update_learning_and_filter_branches(db_session: Session) -> None:
    """Cobre descendentes vazios, contagem LEARNING, prioridades due_queue e updates."""
    user = User(
        google_sub=f"sub-repo-{uuid4()}",
        email=f"repo_{uuid4()}@example.com",
        name="RepoTester",
    )
    from src.adapters.persistence.repositories import SqlAlchemyUserRepository

    SqlAlchemyUserRepository(db_session).save(user)
    db_session.flush()

    deck_repo = SqlAlchemyDeckRepository(db_session)
    fc_repo = SqlAlchemyFlashcardRepository(db_session)
    map_repo = SqlAlchemyStudyMapRepository(db_session)
    node_repo = SqlAlchemyStudyNodeRepository(db_session)
    edge_repo = SqlAlchemyStudyEdgeRepository(db_session)
    q_repo = SqlAlchemyQuestionRepository(db_session)
    p_repo = SqlAlchemyQuestionProgressRepository(db_session)
    k_repo = SqlAlchemyKnowledgeSourceRepository(db_session)
    a_repo = SqlAlchemyReviewAuditRepository(db_session)

    assert deck_repo.get_descendant_ids(user.id, uuid4()) == []

    deck = deck_repo.save(Deck(owner_id=user.id, name="Baralho Repo"))
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    fc_repo.save(
        Flashcard(
            deck_id=deck.id,
            owner_id=user.id,
            front_text="F",
            back_text="B",
            state="LEARNING",
            stability=1.0,
            difficulty=5.0,
            due_at=now + timedelta(minutes=5),
        )
    )
    grouped = fc_repo.count_stats_by_deck(user.id, now)
    assert grouped[deck.id]["learning"] == 1

    smap = map_repo.save(StudyMap(owner_id=user.id, title="Mapa 1"))
    smap.title = "Mapa 1 Atualizado"
    assert map_repo.save(smap).title == "Mapa 1 Atualizado"

    n1 = node_repo.save(StudyNode(map_id=smap.id, title="N1"))
    n2 = node_repo.save(StudyNode(map_id=smap.id, title="N2"))
    edge = edge_repo.save(
        StudyEdge(map_id=smap.id, source_node_id=n1.id, target_node_id=n2.id, required_level=1)
    )
    edge.required_level = 3
    assert edge_repo.update(edge).required_level == 3

    ks = k_repo.save(
        KnowledgeSource(
            owner_id=user.id, node_id=n1.id, title="K1", content_type="TEXT", raw_text="Texto"
        )
    )
    ks.title = "K1 Editado"
    assert k_repo.save(ks).title == "K1 Editado"

    q_learn_due = Question(owner_id=user.id, node_id=n1.id, prompt="Q0", expected_answer="A0")
    q_rev_due = Question(owner_id=user.id, node_id=n1.id, prompt="Q1", expected_answer="A1")
    q_new = Question(owner_id=user.id, node_id=n1.id, prompt="Q2", expected_answer="A2")
    q_learn_ahead = Question(owner_id=user.id, node_id=n1.id, prompt="Q3", expected_answer="A3")
    for q_obj in (q_learn_due, q_rev_due, q_new, q_learn_ahead):
        q_repo.save(q_obj)
    p_repo.save(
        UserQuestionProgress(
            user_id=user.id,
            question_id=q_learn_due.id,
            state="LEARNING",
            stability=1.0,
            difficulty=5.0,
            due_at=now - timedelta(minutes=1),
        )
    )
    p_repo.save(
        UserQuestionProgress(
            user_id=user.id,
            question_id=q_rev_due.id,
            state="REVIEW",
            stability=5.0,
            difficulty=5.0,
            due_at=now - timedelta(days=1),
        )
    )
    p_repo.save(
        UserQuestionProgress(user_id=user.id, question_id=q_new.id, state="NEW", due_at=now)
    )
    p_repo.save(
        UserQuestionProgress(
            user_id=user.id,
            question_id=q_learn_ahead.id,
            state="LEARNING",
            stability=1.0,
            difficulty=5.0,
            due_at=now + timedelta(minutes=10),
        )
    )

    due_queue = p_repo.get_due_questions(
        user_id=user.id,
        now=now,
        learn_ahead_cutoff=now + timedelta(minutes=20),
    )
    assert [item.question_id for item in due_queue] == [
        q_learn_due.id,
        q_rev_due.id,
        q_new.id,
        q_learn_ahead.id,
    ]
    assert a_repo.list_by_user(user.id, map_id=smap.id) == []
    assert a_repo.count_by_user(user.id, map_id=smap.id) == 0


def test_auth_media_performance_and_web_flashcard_edge_branches(
    client: TestClient,
    db_session: Session,
    stub_google_client: StubGoogleClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cobre erros de OAuth API/Web, delete_account 404, mídia 400, export 400 e Undo vazio."""
    user, headers = create_user_and_headers(db_session, email="edge_misc@example.com")

    # web/auth_controllers: _safe_redirect_url vazio, host config match, https lambda-url e state inválido
    assert client.get("/auth/login?next=").status_code == 200
    r_lambda = client.get(
        "/auth/google",
        headers={"host": "study.lambda-url.us-east-1.on.aws"},
        follow_redirects=False,
    )
    assert r_lambda.status_code == 303
    assert (
        "https%3A%2F%2Fstudy.lambda-url" in r_lambda.headers["location"]
        or "https://study.lambda-url" in r_lambda.headers["location"]
    )

    monkeypatch.setattr(settings, "GOOGLE_REDIRECT_URI", "https://app.example.com/auth/callback")
    r_conf = client.get(
        "/auth/google",
        headers={"host": "app.example.com", "x-forwarded-proto": "https"},
        follow_redirects=False,
    )
    assert r_conf.status_code == 303
    assert "app.example.com" in r_conf.headers["location"]
    monkeypatch.undo()

    # verify_oauth_state -> None sem cookie oauth_state
    client.cookies.clear()
    assert (
        client.get("/auth/callback?code=abc&state=tampered", follow_redirects=False).status_code
        == 400
    )

    # web/auth_controllers: exceção em exchange_code redireciona para /auth/login?error=...
    orig_exchange = stub_google_client.exchange_code_for_user_info

    def _boom(code: str, redirect_uri: str) -> Any:
        raise RuntimeError("Falha de rede no Google")

    monkeypatch.setattr(stub_google_client, "exchange_code_for_user_info", _boom)
    r_valid_redir = client.get("/auth/google", follow_redirects=False)
    valid_state = (r_valid_redir.cookies.get("oauth_state") or "").strip('"')
    client.cookies.set("oauth_state", valid_state)
    cb_fail = client.get(
        "/auth/callback",
        params={"code": "ok", "state": valid_state},
        follow_redirects=False,
    )
    assert cb_fail.status_code == 303
    assert "/auth/login?error=" in cb_fail.headers["location"]

    # api/auth_controllers: UnauthorizedError 401 e DomainException/RuntimeError
    def _unauth(id_token: str) -> Any:
        raise UnauthorizedError("Token Google rejeitado.")

    monkeypatch.setattr(stub_google_client, "verify_id_token", _unauth)
    assert client.post("/api/v1/auth/google", json={"id_token": "bad"}).status_code == 401

    # api/auth_controllers: usuário não encontrado após provisionamento (user=None -> 81/95-96)
    monkeypatch.setattr(stub_google_client, "exchange_code_for_user_info", orig_exchange)
    from src.adapters.persistence.repositories import SqlAlchemyUserRepository

    monkeypatch.setattr(SqlAlchemyUserRepository, "get_by_id", lambda self, uid: None)
    assert client.post("/api/v1/auth/google", json={"code": "ok"}).status_code == 401
    monkeypatch.undo()

    # delete_account_api 404 para usuário inexistente
    ghost_user = User(google_sub="ghost-sub", email="ghost@example.com", name="Ghost")
    with pytest.raises(HTTPException) as exc_404:
        delete_account_api(current_user=ghost_user, db=db_session)
    assert exc_404.value.status_code == 404

    # media_controllers: chave vazia/espaços -> 400
    assert client.get("/api/v1/media/files/%20", headers=headers).status_code == 400

    # performance_controllers: formato inválido diretamente no handler -> 400
    with pytest.raises(HTTPException) as exc_fmt:
        export_user_data_api(format="xml", current_user=user, db=db_session)
    assert exc_fmt.value.status_code == 400

    # web/flashcard_controllers: Undo em baralho sem revisões cai no except DomainException (256-258)
    deck_id = client.post(
        "/api/v1/decks",
        json={"name": "Deck Undo Vazio"},
        headers=headers,
    ).json()["id"]
    undo_web = client.post(f"/flashcards/decks/{deck_id}/study/undo", headers=headers)
    assert undo_web.status_code == 200
    assert "Nenhuma revisão recente" in undo_web.text
    _ = get_google_client


def test_flashcard_and_study_tree_api_error_handlers(
    client: TestClient,
    db_session: Session,
) -> None:
    """Cobre todos os mapeamentos 400/403/404/409 em Flashcard API e Study Tree API."""
    _, h1 = create_user_and_headers(db_session, email="err_u1@example.com")
    _, h2 = create_user_and_headers(db_session, email="err_u2@example.com")
    missing = str(uuid4())

    # --- Flashcard / Deck API error handlers ---
    assert (
        client.post(
            "/api/v1/decks", json={"name": "Pai", "parent_id": missing}, headers=h1
        ).status_code
        == 404
    )
    assert client.post("/api/v1/decks", json={"name": "   "}, headers=h1).status_code == 400
    d1 = client.post("/api/v1/decks", json={"name": "Duplicado"}, headers=h1).json()["id"]
    assert client.post("/api/v1/decks", json={"name": "Duplicado"}, headers=h1).status_code == 409
    assert (
        client.post(
            "/api/v1/decks", json={"name": "Filho Alheio", "parent_id": d1}, headers=h2
        ).status_code
        == 403
    )

    d2 = client.post("/api/v1/decks", json={"name": "OutroNome"}, headers=h1).json()["id"]
    assert (
        client.patch(f"/api/v1/decks/{missing}", json={"name": "X"}, headers=h1).status_code == 404
    )
    assert (
        client.patch(f"/api/v1/decks/{d1}", json={"name": "OutroNome"}, headers=h1).status_code
        == 409
    )
    assert client.patch(f"/api/v1/decks/{d1}", json={"name": "Hack"}, headers=h2).status_code == 403
    assert client.patch(f"/api/v1/decks/{d1}", json={"name": "   "}, headers=h1).status_code == 400

    assert client.delete(f"/api/v1/decks/{missing}", headers=h1).status_code == 404
    assert client.delete(f"/api/v1/decks/{d1}", headers=h2).status_code == 403
    assert client.get(f"/api/v1/decks/{d1}/cards", headers=h2).status_code == 403

    assert (
        client.post(
            "/api/v1/flashcards",
            json={"deck_id": missing, "front_text": "F", "back_text": "B"},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/flashcards",
            json={"deck_id": d1, "front_text": "F", "back_text": "B"},
            headers=h2,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/flashcards",
            json={"deck_id": d1, "front_text": "", "back_text": ""},
            headers=h1,
        ).status_code
        == 400
    )

    assert (
        client.post(
            "/api/v1/flashcards/batch",
            json={"deck_id": missing, "items": [{"front_text": "F", "back_text": "B"}]},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/flashcards/batch",
            json={"deck_id": d1, "items": [{"front_text": "F", "back_text": "B"}]},
            headers=h2,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/flashcards/batch",
            json={"deck_id": d1, "items": [], "csv_text": ""},
            headers=h1,
        ).status_code
        == 400
    )

    card_id = client.post(
        "/api/v1/flashcards",
        json={"deck_id": d1, "front_text": "Perg", "back_text": "Resp"},
        headers=h1,
    ).json()["id"]
    assert client.get(f"/api/v1/flashcards/{missing}", headers=h1).status_code == 404
    assert (
        client.patch(
            f"/api/v1/flashcards/{missing}",
            json={"front_text": "x", "back_text": "y"},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/flashcards/{card_id}",
            json={"front_text": "x", "back_text": "y"},
            headers=h2,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/flashcards/{card_id}",
            json={"front_text": "", "back_text": ""},
            headers=h1,
        ).status_code
        == 400
    )

    assert client.post(f"/api/v1/flashcards/{missing}/suspend", headers=h1).status_code == 404
    assert client.post(f"/api/v1/flashcards/{card_id}/suspend", headers=h2).status_code == 403
    assert client.delete(f"/api/v1/flashcards/{missing}", headers=h1).status_code == 404
    assert client.delete(f"/api/v1/flashcards/{card_id}", headers=h2).status_code == 403

    assert client.get(f"/api/v1/decks/{missing}/study/next", headers=h1).status_code == 404
    assert client.get(f"/api/v1/decks/{d1}/study/next", headers=h2).status_code == 403

    assert (
        client.post(
            f"/api/v1/flashcards/{missing}/review", json={"rating": 3}, headers=h1
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/flashcards/{card_id}/review", json={"rating": 3}, headers=h2
        ).status_code
        == 403
    )
    assert client.post(f"/api/v1/flashcards/{card_id}/suspend", headers=h1).status_code == 200
    assert (
        client.post(
            f"/api/v1/flashcards/{card_id}/review", json={"rating": 3}, headers=h1
        ).status_code
        == 400
    )

    assert client.post(f"/api/v1/flashcards/undo?deck_id={missing}", headers=h1).status_code == 404
    assert client.post(f"/api/v1/flashcards/undo?deck_id={d1}", headers=h2).status_code == 403

    assert client.delete(f"/api/v1/decks/{d2}", headers=h1).status_code == 204

    # --- Study Tree RPG API error handlers ---
    assert (
        client.post(
            "/api/v1/study-maps",
            json={"title": "Sub Orfão", "parent_node_id": missing},
            headers=h1,
        ).status_code
        == 404
    )
    assert client.post("/api/v1/study-maps", json={"title": "   "}, headers=h1).status_code == 400

    map_id = client.post("/api/v1/study-maps", json={"title": "Mapa Erros"}, headers=h1).json()[
        "id"
    ]
    n1_id = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "N1"},
        headers=h1,
    ).json()["id"]
    n2_id = client.post(
        f"/api/v1/study-maps/{map_id}/nodes",
        json={"title": "N2"},
        headers=h1,
    ).json()["id"]

    assert (
        client.post(
            "/api/v1/study-maps",
            json={"title": "Submap Roubado", "parent_node_id": n1_id},
            headers=h2,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/study-maps/{missing}", headers=h1).status_code == 404

    assert (
        client.post(
            f"/api/v1/study-maps/{missing}/nodes", json={"title": "N"}, headers=h1
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes", json={"title": "N"}, headers=h2
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes", json={"title": "   "}, headers=h1
        ).status_code
        == 400
    )

    assert (
        client.patch(
            f"/api/v1/study-maps/{missing}/nodes/positions-batch",
            json={"positions": [{"node_id": n1_id, "pos_x": 1.0, "pos_y": 2.0}]},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/study-maps/{map_id}/nodes/positions-batch",
            json={"positions": [{"node_id": n1_id, "pos_x": 1.0, "pos_y": 2.0}]},
            headers=h2,
        ).status_code
        == 403
    )

    assert (
        client.patch(
            f"/api/v1/study-maps/{map_id}/nodes/{missing}",
            json={"title": "Y"},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}",
            json={"title": "   "},
            headers=h1,
        ).status_code
        == 400
    )

    assert (
        client.delete(f"/api/v1/study-maps/{map_id}/nodes/{missing}", headers=h1).status_code == 404
    )
    assert (
        client.delete(f"/api/v1/study-maps/{map_id}/nodes/{n1_id}", headers=h2).status_code == 403
    )

    assert (
        client.patch(
            f"/api/v1/study-maps/{map_id}/nodes/{missing}/theory",
            json={"theory_content": "abc"},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/theory",
            json={"theory_content": "abc"},
            headers=h2,
        ).status_code
        == 403
    )

    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions",
            json={"prompt": "   ", "expected_answer": "A"},
            headers=h1,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{missing}/questions",
            json={"prompt": "P", "expected_answer": "A"},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions",
            json={"prompt": "P", "expected_answer": "A"},
            headers=h2,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions",
            json={"prompt": "P", "expected_answer": "   "},
            headers=h1,
        ).status_code
        == 400
    )

    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/batch",
            json={"questions": [{"prompt": "   ", "expected_answer": "A"}]},
            headers=h1,
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{missing}/questions/batch",
            json={"questions": [{"prompt": "P", "expected_answer": "A"}]},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/batch",
            json={"questions": [{"prompt": "P", "expected_answer": "A"}]},
            headers=h2,
        ).status_code
        == 403
    )

    q_id = client.post(
        f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions",
        json={"prompt": "Pergunta", "expected_answer": "Resposta"},
        headers=h1,
    ).json()["id"]

    assert (
        client.delete(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/{missing}",
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/{q_id}",
            headers=h2,
        ).status_code
        == 403
    )

    assert (
        client.post(
            f"/api/v1/study-maps/{missing}/nodes/{n1_id}/questions/{q_id}/review",
            json={"rating": 3},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/questions/{q_id}/review",
            json={"rating": 3},
            headers=h2,
        ).status_code
        == 403
    )

    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{missing}/materials",
            json={"title": "Mat", "raw_text": "Texto"},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/materials",
            json={"title": "Mat", "raw_text": "Texto"},
            headers=h2,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/materials",
            json={"title": "Mat", "raw_text": "   "},
            headers=h1,
        ).status_code
        == 400
    )

    assert (
        client.delete(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/materials/{missing}",
            headers=h1,
        ).status_code
        == 404
    )
    mat_id = client.post(
        f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/materials",
        json={"title": "Mat", "raw_text": "Texto"},
        headers=h1,
    ).json()["id"]
    assert (
        client.delete(
            f"/api/v1/study-maps/{map_id}/nodes/{n1_id}/materials/{mat_id}",
            headers=h2,
        ).status_code
        == 403
    )

    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/edges",
            json={"source_node_id": n1_id, "target_node_id": missing, "required_level": 1},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/study-maps/{map_id}/edges",
            json={"source_node_id": n1_id, "target_node_id": n2_id, "required_level": 1},
            headers=h2,
        ).status_code
        == 403
    )
    edge_id = client.post(
        f"/api/v1/study-maps/{map_id}/edges",
        json={"source_node_id": n1_id, "target_node_id": n2_id, "required_level": 1},
        headers=h1,
    ).json()["id"]

    assert (
        client.patch(
            f"/api/v1/study-maps/{map_id}/edges/{missing}",
            json={"required_level": 2},
            headers=h1,
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/study-maps/{map_id}/edges/{edge_id}",
            json={"required_level": 2},
            headers=h2,
        ).status_code
        == 403
    )

    assert (
        client.delete(f"/api/v1/study-maps/{map_id}/edges/{missing}", headers=h1).status_code == 404
    )
    assert (
        client.delete(f"/api/v1/study-maps/{map_id}/edges/{edge_id}", headers=h2).status_code == 403
    )
    assert (
        client.get(f"/api/v1/study-maps/{missing}/nodes/{n1_id}/hub", headers=h1).status_code == 404
    )
