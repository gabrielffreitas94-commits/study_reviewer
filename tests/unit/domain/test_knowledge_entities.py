"""Testes unitários da entidade KnowledgeSource (materiais didáticos vinculados ao Nó)."""

from uuid import uuid4

import pytest

from src.domain.entities import KnowledgeSource
from src.domain.exceptions import DomainValidationError


def test_knowledge_source_creation_and_validation() -> None:
    """Valida criação e invariantes de título e char_count de KnowledgeSource."""
    ks = KnowledgeSource(
        owner_id=uuid4(),
        node_id=uuid4(),
        title="  Resumo de Cálculo  ",
        content_type="PDF",
        char_count=120,
        raw_text="Derivada mede taxa instantânea.",
    )
    assert ks.title == "Resumo de Cálculo"
    assert ks.content_type == "PDF"

    with pytest.raises(DomainValidationError, match="Título"):
        KnowledgeSource(owner_id=uuid4(), node_id=uuid4(), title="A")
    with pytest.raises(DomainValidationError, match="char_count"):
        KnowledgeSource(owner_id=uuid4(), node_id=uuid4(), title="Valido", char_count=-5)
