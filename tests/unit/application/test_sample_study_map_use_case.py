"""Testes unitários de CreateSampleMathStudyMapUseCase (Árvore RPG + Baralho Modelo)."""

from uuid import uuid4

from src.application.use_cases.sample_study_map_use_case import CreateSampleMathStudyMapUseCase
from tests.unit.application.fakes import (
    FakeClockService,
    FakeDeckRepository,
    FakeFlashcardRepository,
    FakeKnowledgeSourceRepository,
    FakeQuestionProgressRepository,
    FakeQuestionRepository,
    FakeStudyEdgeRepository,
    FakeStudyMapRepository,
    FakeStudyNodeRepository,
)


def test_create_sample_math_study_map_and_decks() -> None:
    """Valida criação completa da Árvore de Matemática e Baralho hierárquico de exemplo."""
    owner = uuid4()
    clock = FakeClockService()
    map_repo = FakeStudyMapRepository()
    node_repo = FakeStudyNodeRepository()
    edge_repo = FakeStudyEdgeRepository()
    src_repo = FakeKnowledgeSourceRepository()
    q_repo = FakeQuestionRepository()
    prog_repo = FakeQuestionProgressRepository(q_repo, node_repo, map_repo)
    deck_repo = FakeDeckRepository()
    fc_repo = FakeFlashcardRepository()

    uc = CreateSampleMathStudyMapUseCase(
        map_repo=map_repo,
        node_repo=node_repo,
        edge_repo=edge_repo,
        source_repo=src_repo,
        question_repo=q_repo,
        progress_repo=prog_repo,
        deck_repo=deck_repo,
        flashcard_repo=fc_repo,
        clock_service=clock,
    )
    study_map = uc.execute(owner)
    assert study_map.title == "Matemática Aplicada & Computacional"
    assert len(node_repo.list_by_map(study_map.id)) == 4
    assert len(edge_repo.list_by_map(study_map.id)) == 3
    assert len(q_repo.list_by_owner(owner)) == 4
    assert len(deck_repo.list_by_owner(owner)) == 2
    assert len(fc_repo.list_by_owner(owner)) == 2

    # Executar uma segunda vez não duplica baralho já existente
    uc.execute(owner)
    assert len(deck_repo.list_by_owner(owner)) == 2
