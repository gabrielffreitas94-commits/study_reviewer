"""Testes unitários de materiais didáticos locais vinculados a Nós RPG."""

from uuid import uuid4

import pytest

from src.application.dto.knowledge_dto import CreateKnowledgeSourceRequest
from src.application.use_cases.knowledge_use_cases import (
    DeleteKnowledgeSourceUseCase,
    GetNodeKnowledgeSourcesUseCase,
    IngestKnowledgeSourceUseCase,
)
from src.domain.entities import StudyMap, StudyNode
from src.domain.exceptions import (
    EmptyKnowledgeContentError,
    KnowledgeSourceNotFoundError,
    ResourceOwnershipError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)
from tests.unit.application.fakes import (
    FakeKnowledgeSourceRepository,
    FakeStudyMapRepository,
    FakeStudyNodeRepository,
)


def test_knowledge_source_crud_and_ownership() -> None:
    """Valida criação, listagem e exclusão de materiais em Nós RPG sem chunking por IA."""
    owner = uuid4()
    other = uuid4()
    map_repo = FakeStudyMapRepository()
    node_repo = FakeStudyNodeRepository()
    k_repo = FakeKnowledgeSourceRepository()

    smap = map_repo.save(StudyMap(owner_id=owner, title="Física"))
    node = node_repo.save(StudyNode(map_id=smap.id, title="Termodinâmica"))

    ingest_uc = IngestKnowledgeSourceUseCase(k_repo, node_repo, map_repo)
    list_uc = GetNodeKnowledgeSourcesUseCase(k_repo, node_repo, map_repo)
    del_uc = DeleteKnowledgeSourceUseCase(k_repo)

    res = ingest_uc.execute(
        owner,
        CreateKnowledgeSourceRequest(
            node_id=node.id,
            title="Primeira Lei",
            content="Conservação de energia.",
            content_type="markdown",
        ),
    )
    assert res.content_type == "MARKDOWN"
    assert res.char_count == len("Conservação de energia.")
    assert len(list_uc.execute(owner, node.id)) == 1

    with pytest.raises(EmptyKnowledgeContentError):
        ingest_uc.execute(
            owner, CreateKnowledgeSourceRequest(node_id=node.id, title="Vazio", content="  ")
        )
    with pytest.raises(StudyNodeNotFoundError):
        ingest_uc.execute(
            owner, CreateKnowledgeSourceRequest(node_id=uuid4(), title="T", content="C")
        )
    with pytest.raises(ResourceOwnershipError):
        ingest_uc.execute(
            other, CreateKnowledgeSourceRequest(node_id=node.id, title="T", content="C")
        )
    with pytest.raises(ResourceOwnershipError):
        list_uc.execute(other, node.id)
    with pytest.raises(StudyNodeNotFoundError):
        list_uc.execute(owner, uuid4())

    # Nó órfão (mapa removido)
    orphan_node = node_repo.save(StudyNode(map_id=uuid4(), title="Órfão"))
    with pytest.raises(StudyMapNotFoundError):
        ingest_uc.execute(
            owner, CreateKnowledgeSourceRequest(node_id=orphan_node.id, title="T", content="C")
        )
    with pytest.raises(StudyMapNotFoundError):
        list_uc.execute(owner, orphan_node.id)

    with pytest.raises(ResourceOwnershipError):
        del_uc.execute(other, res.id)
    del_uc.execute(owner, res.id)
    with pytest.raises(KnowledgeSourceNotFoundError):
        del_uc.execute(owner, res.id)
