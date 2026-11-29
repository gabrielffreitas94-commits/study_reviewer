"""Testes de integração de StudyMap, StudyNode e StudyEdge SQLAlchemy."""

from uuid import uuid4

from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyStudyEdgeRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
    SqlAlchemyUserRepository,
)
from src.domain.entities import StudyEdge, StudyMap, StudyNode, User


def test_study_tree_repositories_crud(db_session: Session) -> None:
    """Valida CRUD de mapas, nós, batch positions e arestas com cascade."""
    user = User(google_sub="sub-st", email="st@example.com", name="Árvore")
    SqlAlchemyUserRepository(db_session).save(user)
    db_session.commit()

    map_repo = SqlAlchemyStudyMapRepository(db_session)
    node_repo = SqlAlchemyStudyNodeRepository(db_session)
    edge_repo = SqlAlchemyStudyEdgeRepository(db_session)

    smap = map_repo.save(StudyMap(owner_id=user.id, title="Algoritmos"))
    n1 = node_repo.save(StudyNode(map_id=smap.id, title="Ordenação", pos_x=10, pos_y=20))
    n2 = node_repo.save(StudyNode(map_id=smap.id, title="Grafos", pos_x=30, pos_y=40))
    edge = edge_repo.save(
        StudyEdge(map_id=smap.id, source_node_id=n1.id, target_node_id=n2.id, required_level=1)
    )
    db_session.commit()

    assert map_repo.get_by_id(smap.id) is not None
    assert len(map_repo.list_by_owner(user.id)) == 1
    assert len(node_repo.list_by_map(smap.id)) == 2
    assert edge_repo.get_by_id(edge.id) is not None
    assert len(edge_repo.list_by_map(smap.id)) == 1

    node_repo.update_positions_batch([(n1.id, 99.0, 120.0)])
    node_repo.update_positions_batch([])
    updated_edge = StudyEdge(
        id=edge.id,
        map_id=smap.id,
        source_node_id=n1.id,
        target_node_id=n2.id,
        required_level=3,
        created_at=edge.created_at,
    )
    edge_repo.update_edge(updated_edge)
    db_session.commit()

    fetched_n1 = node_repo.get_by_id(n1.id)
    assert fetched_n1 is not None
    assert fetched_n1.pos_x == 99.0
    fetched_e = edge_repo.get_by_id(edge.id)
    assert fetched_e is not None
    assert fetched_e.required_level == 3

    edge_repo.delete(edge.id)
    edge_repo.delete(uuid4())
    node_repo.delete(n2.id)
    node_repo.delete(uuid4())
    map_repo.delete(smap.id)
    map_repo.delete(uuid4())
    db_session.commit()
    assert map_repo.get_by_id(smap.id) is None
