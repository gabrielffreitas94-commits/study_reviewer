"""Testes unitários das entidades da Árvore RPG (StudyMap, StudyNode, StudyEdge, UserNodeProgress)."""

from uuid import uuid4

import pytest

from src.domain.entities import StudyEdge, StudyMap, StudyNode, UserNodeProgress
from src.domain.exceptions import DomainValidationError, SelfReferencingEdgeError


def test_study_map_and_submap_validation() -> None:
    """Valida criação e limites do Mapa RPG e Sub-mapa."""
    uid, parent_nid = uuid4(), uuid4()
    root_map = StudyMap(owner_id=uid, title="  Computação  ", description="   ")
    assert root_map.title == "Computação"
    assert root_map.description is None
    assert root_map.is_submap is False

    sub = StudyMap(owner_id=uid, title="Grafos", parent_node_id=parent_nid)
    assert sub.is_submap is True

    with pytest.raises(DomainValidationError, match="vazio"):
        StudyMap(owner_id=uid, title="   ")
    with pytest.raises(DomainValidationError, match="200"):
        StudyMap(owner_id=uid, title="x" * 201)


def test_study_node_validation_and_position_update() -> None:
    """Valida criação, sanitização de descrição, update_position e limites de título."""
    mid = uuid4()
    node = StudyNode(
        map_id=mid, title="  Grafos  ", description="  BFS/DFS  ", theory_content=" # O(V+E) "
    )
    assert node.title == "Grafos"
    assert node.description == "BFS/DFS"
    node.update_position(120.5, -40.0)
    assert node.pos_x == 120.5
    assert node.pos_y == -40.0
    node.update_theory("  ## Resumo Atualizado  ")
    assert node.theory_content == "## Resumo Atualizado"

    node_no_desc = StudyNode(map_id=mid, title="Raiz", description="   ")
    assert node_no_desc.description is None

    with pytest.raises(DomainValidationError, match="vazio"):
        StudyNode(map_id=mid, title="  ")
    with pytest.raises(DomainValidationError, match="150"):
        StudyNode(map_id=mid, title="z" * 151)


def test_study_edge_and_user_node_progress() -> None:
    """Valida self-edge, required_level e intervalo de UserNodeProgress."""
    mid, nid = uuid4(), uuid4()
    with pytest.raises(SelfReferencingEdgeError):
        StudyEdge(map_id=mid, source_node_id=nid, target_node_id=nid)

    unp = UserNodeProgress(user_id=uuid4(), node_id=nid, effective_level=3, is_unlocked=True)
    assert unp.effective_level == 3

    with pytest.raises(DomainValidationError, match="Nível efetivo"):
        UserNodeProgress(user_id=uuid4(), node_id=nid, effective_level=7)
