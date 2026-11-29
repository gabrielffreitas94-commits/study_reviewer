"""DTOs para gerenciamento de materiais didáticos locais vinculados a Nós RPG."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(slots=True, frozen=True)
class CreateKnowledgeSourceRequest:
    """Dados de requisição para ingestão de material didático em um Nó."""

    node_id: UUID
    title: str
    content: str
    content_type: str = "TEXT"


@dataclass(slots=True, frozen=True)
class KnowledgeSourceResponse:
    """Representação serializável de uma fonte de conhecimento."""

    id: UUID
    node_id: UUID
    title: str
    content_type: str
    char_count: int
    raw_text: str
    created_at: str
