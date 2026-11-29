"""Testes unitários direcionados para fechamento de 100% de cobertura de ramos e exceções."""

import asyncio
import io
import json
import sqlite3
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import zstandard as zstd

from src.application.dto.flashcard_dto import (
    BatchCreateFlashcardsDTO,
    ReviewFlashcardInputDTO,
    UpdateFlashcardDTO,
)
from src.application.dto.question_dto import ReviewQuestionInputDTO
from src.application.ports.media_storage import build_user_media_key
from src.application.use_cases import anki_import_use_case as apkg_mod
from src.application.use_cases.anki_import_use_case import ImportAnkiPackageUseCase
from src.application.use_cases.deck_use_cases import ensure_deck_path
from src.application.use_cases.flashcard_use_cases import (
    BatchCreateFlashcardsUseCase,
    DeleteFlashcardUseCase,
    GetNextDueFlashcardUseCase,
    ListDeckFlashcardsUseCase,
    ReviewFlashcardUseCase,
    ToggleSuspendFlashcardUseCase,
    UndoLastFlashcardReviewUseCase,
    UpdateFlashcardUseCase,
)
from src.application.use_cases.question_use_cases import ReviewQuestionUseCase
from src.application.use_cases.sample_study_map_use_case import CreateSampleMathStudyMapUseCase
from src.application.use_cases.study_tree_use_cases import (
    GetNodeStudyHubUseCase,
    GetStudyMapGraphUseCase,
    ReviewNodeQuestionUseCase,
    _FallbackClockService,
    _get_now,
    _get_today,
    _require_map_owner,
)
from src.domain.entities import (
    Deck,
    Flashcard,
    Question,
    ReviewAuditLog,
    StudyEdge,
    StudyMap,
    StudyNode,
)
from src.domain.exceptions import (
    DeckNotFoundError,
    DomainValidationError,
    FlashcardNotFoundError,
    MediaValidationError,
    QuestionNotFoundError,
    ResourceOwnershipError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)
from src.domain.fsrs import FSRSConfig, FSRSSchedulerService, FSRSState, _ensure_utc
from src.domain.services import StudyStatisticsCalculatorService
from tests.unit.application.fakes import (
    FakeClockService,
    FakeDeckRepository,
    FakeFlashcardRepository,
    FakeKnowledgeSourceRepository,
    FakeMediaStorage,
    FakeQuestionProgressRepository,
    FakeQuestionRepository,
    FakeReviewAuditRepository,
    FakeStudyEdgeRepository,
    FakeStudyMapRepository,
    FakeStudyNodeRepository,
)


def _build_minimal_sqlite_bytes(deck_name: str = "Default") -> bytes:
    buf = io.BytesIO()
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE col (decks TEXT)")
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, flds TEXT, tags TEXT)")
    conn.execute("CREATE TABLE cards (id INTEGER PRIMARY KEY, nid INTEGER, did INTEGER)")
    decks_json = json.dumps({"1": {"name": deck_name}})
    conn.execute("INSERT INTO col (decks) VALUES (?)", (decks_json,))
    conn.execute(
        "INSERT INTO notes (id, flds, tags) VALUES (1, ?, ?)", ("Frente\x1fVerso", " tag1 ")
    )
    conn.execute("INSERT INTO cards (id, nid, did) VALUES (10, 1, 1)")
    conn.commit()
    for line in conn.iterdump():
        buf.write((line + "\n").encode("utf-8"))
    conn.close()

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "c.sqlite"
        c2 = sqlite3.connect(str(p))
        c2.executescript(buf.getvalue().decode("utf-8"))
        c2.commit()
        c2.close()
        return p.read_bytes()


def test_domain_and_ports_edge_cases() -> None:
    """Cobre datetime naive no FSRS, cartões NEW/undone nas estatísticas e MIME fallback."""
    naive = datetime(2026, 11, 29, 12, 0)
    assert _ensure_utc(naive).tzinfo == UTC

    uid = uuid4()
    did = uuid4()
    new_card = Flashcard(
        deck_id=did,
        owner_id=uid,
        front_text="Pergunta",
        back_text="Resposta",
        state="NEW",
        stability=0.0,
    )
    undone_log = ReviewAuditLog(
        user_id=uid,
        item_type="FLASHCARD",
        historical_collection_name="Deck X",
        historical_topic_name="Topico X",
        review_date=naive.date(),
        rating=3,
        state_before="NEW",
        state_after="LEARNING",
        stability_before=0.0,
        stability_after=1.0,
        difficulty_before=5.0,
        difficulty_after=5.0,
        due_before=datetime(2026, 11, 29, 12, 0, tzinfo=UTC),
        due_after=datetime(2026, 11, 29, 12, 10, tzinfo=UTC),
        is_undone=True,
    )
    stats = StudyStatisticsCalculatorService.compute_metrics(
        logs=[undone_log],
        progresses=[],
        flashcards=[new_card],
        reference_date=naive.date(),
    )
    assert stats.new_items_count == 1
    assert StudyStatisticsCalculatorService.compute_collection_performances([undone_log]) == []

    key = build_user_media_key(
        user_id=uid,
        media_type="package",
        mime_type="application/x-unknown-binary",
    )
    assert key.endswith(".apkg")
    _ = FSRSSchedulerService.preview_intervals(FSRSState(due_at=naive), naive, FSRSConfig())


def test_anki_import_edge_cases_and_protobuf_wire_types(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cobre validações ZIP/Zstd, varints protobuf e fallbacks de mídia/deck legado."""

    async def _run() -> None:
        deck_repo = FakeDeckRepository()
        fc_repo = FakeFlashcardRepository()
        storage = FakeMediaStorage()
        clock = FakeClockService()
        uc = ImportAnkiPackageUseCase(deck_repo, fc_repo, storage, clock)
        uid = uuid4()

        monkeypatch.setattr(apkg_mod, "MAX_APKG_BYTES", 8)
        with pytest.raises(MediaValidationError, match="limite máximo"):
            await uc.execute(uid, "grande.apkg", b"0123456789")
        monkeypatch.undo()

        bad_path_buf = io.BytesIO()
        with zipfile.ZipFile(bad_path_buf, "w") as zf:
            zf.writestr("\\evil.txt", b"x")
        with pytest.raises(MediaValidationError, match="caminhos inseguros"):
            apkg_mod._validate_zip_archive(bad_path_buf.getvalue())

        bomb_buf = io.BytesIO()
        with zipfile.ZipFile(bomb_buf, "w") as zf:
            zf.writestr("collection.anki21", b"A" * 50)
        monkeypatch.setattr(apkg_mod, "_MAX_UNCOMPRESSED_APKG_BYTES", 10)
        with pytest.raises(MediaValidationError, match="Zip Bomb"):
            apkg_mod._validate_zip_archive(bomb_buf.getvalue())
        monkeypatch.undo()

        with zipfile.ZipFile(bomb_buf, "r") as zf:
            with pytest.raises(MediaValidationError, match="limite de memória"):
                apkg_mod._read_zip_member_bounded(zf, "collection.anki21", 10)

        compressed_big = zstd.ZstdCompressor().compress(b"B" * 1024)
        with pytest.raises(MediaValidationError, match="excedem o limite seguro"):
            apkg_mod._decompress_zstd_bounded(compressed_big, 20)

        with pytest.raises(ValueError, match="Varint malformado"):
            apkg_mod._read_varint(b"\x80" * 11 + b"\x00", 0)
        with pytest.raises(ValueError, match="Varint truncado"):
            apkg_mod._read_varint(b"\x80", 0)

        # _parse_media_entry_name com wire types 0, 1, 5 e desconhecido (3)
        entry_payload = (
            bytes([(2 << 3) | 0, 1])
            + bytes([(3 << 3) | 1])
            + b"\x00" * 8
            + bytes([(4 << 3) | 5])
            + b"\x00" * 4
            + bytes([(5 << 3) | 3])
        )
        assert apkg_mod._parse_media_entry_name(entry_payload) == ""

        # _parse_media_protobuf com wire types 0, 1, 5, 3 e erro truncado
        outer_wire_mix = (
            bytes([(2 << 3) | 0, 5])
            + bytes([(3 << 3) | 1])
            + b"\x00" * 8
            + bytes([(4 << 3) | 5])
            + b"\x00" * 4
            + bytes([(1 << 3) | 2, len(entry_payload)])
            + entry_payload
            + bytes([(5 << 3) | 3])
        )
        assert apkg_mod._parse_media_protobuf(outer_wire_mix) == {}
        assert apkg_mod._parse_media_protobuf(b"\x80") == {}

        # ZIP com media vazio e sem coleção
        empty_media_zip = io.BytesIO()
        with zipfile.ZipFile(empty_media_zip, "w") as zf:
            zf.writestr("media", b"")
        with zipfile.ZipFile(empty_media_zip, "r") as zf:
            assert apkg_mod._parse_media_manifest(zf) == {}

        # Pacote legado anki21 com mídia referenciada diretamente pelo nome original e deck Default
        sqlite_bytes = _build_minimal_sqlite_bytes(deck_name="Default")
        legacy_zip = io.BytesIO()
        with zipfile.ZipFile(legacy_zip, "w") as zf:
            zf.writestr("collection.anki21", sqlite_bytes)
            zf.writestr("media", json.dumps({"99": "figura.png"}).encode("utf-8"))
            zf.writestr("figura.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

        result = await uc.execute(uid, "MeuBaralhoAnki.apkg", legacy_zip.getvalue())
        assert result.cards_imported == 1
        decks = deck_repo.list_by_owner(uid)
        assert any(d.name == "MeuBaralhoAnki" for d in decks)

    asyncio.run(_run())


def test_deck_question_sample_and_flashcard_use_case_branches() -> None:
    """Cobre erros de integridade, separadores CSV, filas due_learning e Undo."""

    async def _run() -> None:
        uid = uuid4()
        other_uid = uuid4()
        deck_repo = FakeDeckRepository()
        fc_repo = FakeFlashcardRepository()
        audit_repo = FakeReviewAuditRepository()
        storage = FakeMediaStorage()
        clock = FakeClockService()

        with pytest.raises(DomainValidationError, match="vazio"):
            ensure_deck_path(deck_repo, uid, "  ::  ")

        q_repo = FakeQuestionRepository()
        n_repo = FakeStudyNodeRepository()
        m_repo = FakeStudyMapRepository()
        p_repo = FakeQuestionProgressRepository(q_repo, n_repo, m_repo)
        k_repo = FakeKnowledgeSourceRepository()
        e_repo = FakeStudyEdgeRepository()

        orphan_q = Question(owner_id=uid, node_id=uuid4(), prompt="Q?", expected_answer="R")
        q_repo.save(orphan_q)
        rev_q_uc = ReviewQuestionUseCase(q_repo, p_repo, audit_repo, n_repo, m_repo, clock)
        with pytest.raises(StudyNodeNotFoundError):
            rev_q_uc.execute(uid, ReviewQuestionInputDTO(question_id=orphan_q.id, rating=3))

        orphan_node = StudyNode(map_id=uuid4(), title="Nó Órfão")
        n_repo.save(orphan_node)
        q_missing_map = Question(
            owner_id=uid, node_id=orphan_node.id, prompt="Q2?", expected_answer="R2"
        )
        q_repo.save(q_missing_map)
        with pytest.raises(StudyMapNotFoundError):
            rev_q_uc.execute(uid, ReviewQuestionInputDTO(question_id=q_missing_map.id, rating=3))

        sample_uc = CreateSampleMathStudyMapUseCase(m_repo, n_repo, e_repo, k_repo, q_repo, p_repo)
        sample_uc._seed_sample_decks(uid, clock.now())

        deck = deck_repo.save(Deck(owner_id=uid, name="Deck A"))
        batch_uc = BatchCreateFlashcardsUseCase(deck_repo, fc_repo, clock)

        with pytest.raises(DeckNotFoundError):
            batch_uc.execute(uid, BatchCreateFlashcardsDTO(deck_id=uuid4()))
        with pytest.raises(ResourceOwnershipError):
            batch_uc.execute(other_uid, BatchCreateFlashcardsDTO(deck_id=deck.id))
        with pytest.raises(DomainValidationError, match="Máximo de 1000"):
            big_csv = "\n".join(f"Q{i},A{i}" for i in range(1001))
            batch_uc.execute(uid, BatchCreateFlashcardsDTO(deck_id=deck.id, csv_text=big_csv))

        ids = batch_uc.execute(
            uid,
            BatchCreateFlashcardsDTO(
                deck_id=deck.id,
                csv_text="#separator: semicolon\n\nF1;B1\nF2;B2",
            ),
        )
        batch_uc.execute(
            uid,
            BatchCreateFlashcardsDTO(deck_id=deck.id, csv_text="TabQ\tTabA"),
        )
        batch_uc.execute(
            uid,
            BatchCreateFlashcardsDTO(deck_id=deck.id, csv_text="CommaQ,CommaA"),
        )
        assert len(ids) == 2

        upd_uc = UpdateFlashcardUseCase(deck_repo, fc_repo, clock, storage)
        with pytest.raises(FlashcardNotFoundError):
            await upd_uc.execute(uid, uuid4(), UpdateFlashcardDTO(front_text="x", back_text="y"))
        with pytest.raises(DeckNotFoundError):
            await upd_uc.execute(
                uid, ids[0], UpdateFlashcardDTO(deck_id=uuid4(), front_text="x", back_text="y")
            )
        other_deck = deck_repo.save(Deck(owner_id=other_uid, name="Deck B"))
        with pytest.raises(ResourceOwnershipError):
            await upd_uc.execute(
                uid,
                ids[0],
                UpdateFlashcardDTO(deck_id=other_deck.id, front_text="x", back_text="y"),
            )

        susp_uc = ToggleSuspendFlashcardUseCase(fc_repo)
        with pytest.raises(FlashcardNotFoundError):
            susp_uc.execute(uid, uuid4())
        with pytest.raises(ResourceOwnershipError):
            susp_uc.execute(other_uid, ids[0])

        del_uc = DeleteFlashcardUseCase(fc_repo, storage)
        with pytest.raises(ResourceOwnershipError):
            await del_uc.execute(other_uid, ids[0])

        list_uc = ListDeckFlashcardsUseCase(deck_repo, fc_repo, storage)
        with pytest.raises(ResourceOwnershipError):
            await list_uc.execute(other_uid, deck.id)

        due_uc = GetNextDueFlashcardUseCase(deck_repo, fc_repo, audit_repo, clock, storage)
        with pytest.raises(DeckNotFoundError):
            await due_uc.execute(uid, uuid4())
        with pytest.raises(ResourceOwnershipError):
            await due_uc.execute(other_uid, deck.id)

        # Cria carta vencida em LEARNING para cobrir fila due_learning
        learn_card = fc_repo.save(
            Flashcard(
                deck_id=deck.id,
                owner_id=uid,
                front_text="Learning Due",
                back_text="B",
                state="LEARNING",
                stability=1.0,
                difficulty=5.0,
                due_at=clock.now() - timedelta(minutes=2),
            )
        )

        class _GhostDescendantDeckRepo(FakeDeckRepository):
            def get_descendant_ids(self, owner_id: UUID, deck_id: UUID) -> list[UUID]:
                return [*super().get_descendant_ids(owner_id, deck_id), uuid4()]

        ghost_repo = _GhostDescendantDeckRepo()
        ghost_repo.decks = deck_repo.decks
        due_ghost_uc = GetNextDueFlashcardUseCase(ghost_repo, fc_repo, audit_repo, clock, storage)
        next_due = await due_ghost_uc.execute(uid, deck.id)
        assert next_due.card is not None
        assert next_due.card.id == learn_card.id

        rev_fc_uc = ReviewFlashcardUseCase(deck_repo, fc_repo, audit_repo, clock)
        with pytest.raises(FlashcardNotFoundError):
            rev_fc_uc.execute(uid, ReviewFlashcardInputDTO(flashcard_id=uuid4(), rating=3))
        with pytest.raises(ResourceOwnershipError):
            rev_fc_uc.execute(other_uid, ReviewFlashcardInputDTO(flashcard_id=ids[0], rating=3))

        orphan_card = fc_repo.save(
            Flashcard(deck_id=uuid4(), owner_id=uid, front_text="Orphan", back_text="B")
        )
        with pytest.raises(DeckNotFoundError):
            rev_fc_uc.execute(uid, ReviewFlashcardInputDTO(flashcard_id=orphan_card.id, rating=3))

        undo_uc = UndoLastFlashcardReviewUseCase(deck_repo, fc_repo, audit_repo)
        with pytest.raises(DeckNotFoundError):
            undo_uc.execute(uid, deck_id=uuid4())
        with pytest.raises(ResourceOwnershipError):
            undo_uc.execute(other_uid, deck_id=deck.id)

        rev_fc_uc.execute(uid, ReviewFlashcardInputDTO(flashcard_id=ids[0], rating=3))
        fc_repo.delete(ids[0])
        with pytest.raises(FlashcardNotFoundError):
            undo_uc.execute(uid, deck_id=deck.id)

        clock.set_now(clock.now() + timedelta(seconds=5))
        rev_fc_uc.execute(uid, ReviewFlashcardInputDTO(flashcard_id=ids[1], rating=3))
        fc_repo.cards[ids[1]].owner_id = other_uid
        with pytest.raises(ResourceOwnershipError):
            undo_uc.execute(uid, deck_id=deck.id)
        _ = k_repo

    asyncio.run(_run())


def test_study_tree_use_cases_fallback_clock_and_unlock_branches() -> None:
    """Cobre _FallbackClockService, erros ReviewNodeQuestion e multi-prereq em desbloqueio."""
    fb = _FallbackClockService()
    assert fb.today().year >= 2026
    assert fb.now().tzinfo == UTC
    assert _get_now(None).tzinfo == UTC
    assert _get_today(None).year >= 2026

    uid = uuid4()
    other = uuid4()
    m_repo = FakeStudyMapRepository()
    n_repo = FakeStudyNodeRepository()
    e_repo = FakeStudyEdgeRepository()
    q_repo = FakeQuestionRepository()
    p_repo = FakeQuestionProgressRepository(q_repo, n_repo, m_repo)
    k_repo = FakeKnowledgeSourceRepository()
    a_repo = FakeReviewAuditRepository()

    with pytest.raises(StudyMapNotFoundError):
        _require_map_owner(m_repo, uuid4(), uid)

    smap = StudyMap(owner_id=uid, title="Mapa Graph", is_public=False)
    m_repo.save(smap)
    n1 = StudyNode(map_id=smap.id, title="N1")
    n2 = StudyNode(map_id=smap.id, title="N2")
    n3 = StudyNode(map_id=smap.id, title="N3")
    for n in (n1, n2, n3):
        n_repo.save(n)

    # Arestas: n1 -> n3 (lvl 1), n2 -> n3 (lvl 1), n1 -> n2 (lvl 6)
    e_repo.save(
        StudyEdge(map_id=smap.id, source_node_id=n1.id, target_node_id=n3.id, required_level=1)
    )
    e_repo.save(
        StudyEdge(map_id=smap.id, source_node_id=n2.id, target_node_id=n3.id, required_level=1)
    )
    e_repo.save(
        StudyEdge(map_id=smap.id, source_node_id=n1.id, target_node_id=n2.id, required_level=6)
    )

    q1 = Question(owner_id=uid, node_id=n1.id, prompt="Q1", expected_answer="A1")
    q2 = Question(owner_id=uid, node_id=n2.id, prompt="Q2", expected_answer="A2")
    q_repo.save(q1)
    q_repo.save(q2)

    graph = GetStudyMapGraphUseCase(m_repo, n_repo, e_repo, q_repo, k_repo, p_repo).execute(
        smap.id, uid
    )
    assert any(n.id == n1.id and n.overdue_questions_count == 1 for n in graph.nodes)

    rev_uc = ReviewNodeQuestionUseCase(m_repo, n_repo, q_repo, p_repo, e_repo, a_repo)
    with pytest.raises(StudyMapNotFoundError):
        rev_uc.execute(uuid4(), n1.id, uid, q1.id, rating=4)
    with pytest.raises(ResourceOwnershipError):
        rev_uc.execute(smap.id, n1.id, other, q1.id, rating=4)
    with pytest.raises(QuestionNotFoundError):
        rev_uc.execute(smap.id, n1.id, uid, uuid4(), rating=4)

    # Revisar q1 (sem progress prévio) -> n1 sobe Nv 0->2, pula aresta n1->n2 (req 6),
    # verifica n2 (não no cache node_levels) como pré-requisito adicional de n3!
    res = rev_uc.execute(smap.id, n1.id, uid, q1.id, rating=4)
    assert isinstance(res["new_node_level"], int)
    assert res["new_node_level"] >= 1
    assert res["unlocked_node_ids"] == []

    # Caso sem arestas de saída (revisar n3 sem progresso nem outgoing)
    q3 = Question(owner_id=uid, node_id=n3.id, prompt="Q3", expected_answer="A3")
    q_repo.save(q3)
    res3 = rev_uc.execute(smap.id, n3.id, uid, q3.id, rating=4)
    assert res3["unlocked_node_ids"] == []

    hub_uc = GetNodeStudyHubUseCase(m_repo, n_repo, p_repo, q_repo, k_repo)
    with pytest.raises(StudyMapNotFoundError):
        hub_uc.execute(uuid4(), uid, n1.id)
