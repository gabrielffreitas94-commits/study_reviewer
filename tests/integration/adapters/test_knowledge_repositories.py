"""Testes de integração de KnowledgeSource vinculado diretamente a Nós RPG."""

from uuid import uuid4

from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyKnowledgeSourceRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
    SqlAlchemyUserRepository,
)
from src.domain.entities import KnowledgeSource, StudyMap, StudyNode, User


def test_knowledge_source_repository_crud(db_session: Session) -> None:
    """Valida criação, consulta por ID/nó e remoção de KnowledgeSource."""
    user = User(google_sub="sub-k", email="k@example.com", name="Material")
    SqlAlchemyUserRepository(db_session).save(user)
    smap = SqlAlchemyStudyMapRepository(db_session).save(StudyMap(owner_id=user.id, title="Mapa K"))
    node = SqlAlchemyStudyNodeRepository(db_session).save(StudyNode(map_id=smap.id, title="Nó K"))
    db_session.commit()

    repo = SqlAlchemyKnowledgeSourceRepository(db_session)
    ks = KnowledgeSource(
        owner_id=user.id,
        node_id=node.id,
        title="Apostila PDF",
        content_type="PDF",
        char_count=15,
        raw_text="Texto extraído.",
    )
    saved = repo.save(ks)
    db_session.commit()

    assert repo.get_by_id(saved.id) is not None
    assert len(repo.list_by_node(node.id)) == 1
    assert repo.delete(saved.id) is True
    assert repo.delete(uuid4()) is False
    db_session.commit()
    assert repo.get_by_id(saved.id) is None
