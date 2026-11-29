"""Testes unitários abrangentes da Árvore de Estudos RPG e Grimório FSRS-4.5."""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from src.application.dto.study_tree_dto import (
    ConnectNodesDTO,
    CreateStudyMapDTO,
    CreateStudyNodeDTO,
    NodePositionDTO,
    UpdateStudyEdgeDTO,
    UpdateStudyNodeDTO,
)
from src.application.use_cases.study_tree_use_cases import (
    ConnectStudyNodesUseCase,
    CreateNodeMaterialUseCase,
    CreateNodeQuestionUseCase,
    CreateStudyMapUseCase,
    CreateStudyNodeUseCase,
    DeleteNodeMaterialUseCase,
    DeleteNodeQuestionUseCase,
    DeleteStudyNodeUseCase,
    DisconnectStudyNodesUseCase,
    GetNodeStudyHubUseCase,
    GetStudyMapGraphUseCase,
    ReviewNodeQuestionUseCase,
    UpdateNodePositionsBatchUseCase,
    UpdateNodeTheoryUseCase,
    UpdateStudyEdgeUseCase,
    UpdateStudyNodeUseCase,
)
from src.domain.exceptions import (
    CyclicDependencyError,
    DomainValidationError,
    EmptyKnowledgeContentError,
    KnowledgeSourceNotFoundError,
    QuestionNotFoundError,
    ResourceOwnershipError,
    StudyEdgeNotFoundError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)
from tests.unit.application.fakes import (
    FakeClockService,
    FakeKnowledgeSourceRepository,
    FakeQuestionProgressRepository,
    FakeQuestionRepository,
    FakeReviewAuditRepository,
    FakeStudyEdgeRepository,
    FakeStudyMapRepository,
    FakeStudyNodeRepository,
)


def test_study_tree_full_workflow_and_fsrs_grimoire() -> None:
    """Testa criação de mapas/sub-mapas, nós, arestas, materiais, perguntas FSRS e treino livre."""
    owner = uuid4()
    other = uuid4()
    clock = FakeClockService()
    map_repo = FakeStudyMapRepository()
    node_repo = FakeStudyNodeRepository()
    edge_repo = FakeStudyEdgeRepository()
    k_repo = FakeKnowledgeSourceRepository()
    q_repo = FakeQuestionRepository()
    prog_repo = FakeQuestionProgressRepository(q_repo, node_repo, map_repo)
    audit_repo = FakeReviewAuditRepository()

    map_uc = CreateStudyMapUseCase(map_repo, node_repo)
    root_map = map_uc.execute(owner, CreateStudyMapDTO(title="Engenharia de Software"))
    assert root_map.parent_node_id is None

    node_uc = CreateStudyNodeUseCase(map_repo, node_repo)
    n1 = node_uc.execute(
        root_map.id, owner, CreateStudyNodeDTO(title="Clean Architecture", pos_x=10, pos_y=20)
    )
    n2 = node_uc.execute(root_map.id, owner, CreateStudyNodeDTO(title="DDD", pos_x=200, pos_y=200))

    # Sub-mapa válido e bloqueio em nó alheio/inexistente
    submap = map_uc.execute(owner, CreateStudyMapDTO(title="Camadas", parent_node_id=n1.id))
    assert submap.parent_node_id == n1.id
    with pytest.raises(StudyNodeNotFoundError):
        map_uc.execute(owner, CreateStudyMapDTO(title="X", parent_node_id=uuid4()))
    with pytest.raises(ResourceOwnershipError):
        map_uc.execute(other, CreateStudyMapDTO(title="X", parent_node_id=n1.id))

    UpdateStudyNodeUseCase(map_repo, node_repo).execute(
        root_map.id, n1.id, owner, UpdateStudyNodeDTO(title="Clean Arch", icon="shield")
    )
    UpdateNodeTheoryUseCase(map_repo, node_repo).execute(
        root_map.id, n1.id, owner, "# Entidades no centro"
    )
    UpdateNodePositionsBatchUseCase(map_repo, node_repo).execute(
        root_map.id, owner, [NodePositionDTO(node_id=n1.id, pos_x=50, pos_y=80)]
    )

    conn_uc = ConnectStudyNodesUseCase(map_repo, node_repo, edge_repo)
    edge = conn_uc.execute(
        root_map.id,
        owner,
        ConnectNodesDTO(source_node_id=n1.id, target_node_id=n2.id, required_level=1),
    )
    with pytest.raises(CyclicDependencyError):
        conn_uc.execute(
            root_map.id, owner, ConnectNodesDTO(source_node_id=n2.id, target_node_id=n1.id)
        )

    UpdateStudyEdgeUseCase(map_repo, edge_repo).execute(
        root_map.id, edge.id, owner, UpdateStudyEdgeDTO(required_level=1)
    )
    with pytest.raises(StudyEdgeNotFoundError):
        UpdateStudyEdgeUseCase(map_repo, edge_repo).execute(
            root_map.id, uuid4(), owner, UpdateStudyEdgeDTO(required_level=2)
        )

    # Cria material e questão em n1
    mat = CreateNodeMaterialUseCase(map_repo, node_repo, k_repo).execute(
        root_map.id, n1.id, owner, "Artigo", "Regra da Dependência."
    )
    with pytest.raises(EmptyKnowledgeContentError):
        CreateNodeMaterialUseCase(map_repo, node_repo, k_repo).execute(
            root_map.id, n1.id, owner, "Vazio", "   "
        )

    q_res = CreateNodeQuestionUseCase(map_repo, node_repo, q_repo, prog_repo, clock).execute(
        root_map.id, n1.id, owner, "Qual a direção das dependências?", "Para dentro (domínio)."
    )
    qid = UUID(str(q_res["id"]))

    # Antes da revisão: n2 bloqueado porque n1 tem nível 0 < required_level 1
    graph_before = GetStudyMapGraphUseCase(
        map_repo, node_repo, edge_repo, q_repo, k_repo, prog_repo, clock
    ).execute(root_map.id, owner)
    g_n2_before = next(n for n in graph_before.nodes if n.id == n2.id)
    assert g_n2_before.is_unlocked is False

    # Revisa n1 com EASY (gradua para REVIEW, nível >= 1) -> desbloqueia n2!
    rev_uc = ReviewNodeQuestionUseCase(
        map_repo, node_repo, q_repo, prog_repo, edge_repo, audit_repo, clock
    )
    rev1 = rev_uc.execute(
        root_map.id, n1.id, owner, qid, difficulty="easy", student_answer="Para dentro"
    )
    assert rev1["is_training_only"] is False
    assert rev1["leveled_up"] is True
    unlocked = rev1["unlocked_node_ids"]
    assert isinstance(unlocked, list)
    assert str(n2.id) in unlocked

    # Treino Livre no mesmo dia quando REVIEW está agendado para o futuro
    rev_free = rev_uc.execute(root_map.id, n1.id, owner, qid, rating=3)
    assert rev_free["is_training_only"] is True

    with pytest.raises(DomainValidationError):
        rev_uc.execute(root_map.id, n1.id, owner, qid)

    hub = GetNodeStudyHubUseCase(map_repo, node_repo, prog_repo, q_repo, k_repo, clock).execute(
        root_map.id, owner, n1.id
    )
    assert len(hub.materials) == 1
    assert len(hub.all_questions) == 1

    # Remoções e erros 404/403
    DeleteNodeMaterialUseCase(map_repo, node_repo, k_repo).execute(
        root_map.id, n1.id, owner, UUID(str(mat["id"]))
    )
    with pytest.raises(KnowledgeSourceNotFoundError):
        DeleteNodeMaterialUseCase(map_repo, node_repo, k_repo).execute(
            root_map.id, n1.id, owner, uuid4()
        )

    DeleteNodeQuestionUseCase(map_repo, node_repo, q_repo).execute(root_map.id, n1.id, owner, qid)
    with pytest.raises(QuestionNotFoundError):
        DeleteNodeQuestionUseCase(map_repo, node_repo, q_repo).execute(
            root_map.id, n1.id, owner, qid
        )

    DisconnectStudyNodesUseCase(map_repo, edge_repo).execute(root_map.id, edge.id, owner)
    with pytest.raises(StudyEdgeNotFoundError):
        DisconnectStudyNodesUseCase(map_repo, edge_repo).execute(root_map.id, edge.id, owner)

    DeleteStudyNodeUseCase(map_repo, node_repo).execute(root_map.id, n2.id, owner)
    with pytest.raises(StudyNodeNotFoundError):
        DeleteStudyNodeUseCase(map_repo, node_repo).execute(root_map.id, n2.id, owner)
    with pytest.raises(StudyMapNotFoundError):
        GetStudyMapGraphUseCase(
            map_repo, node_repo, edge_repo, q_repo, k_repo, prog_repo, clock
        ).execute(uuid4(), owner)
    with pytest.raises(ResourceOwnershipError):
        GetStudyMapGraphUseCase(
            map_repo, node_repo, edge_repo, q_repo, k_repo, prog_repo, clock
        ).execute(root_map.id, other)
    clock.set_now(clock.now() + timedelta(days=1))
