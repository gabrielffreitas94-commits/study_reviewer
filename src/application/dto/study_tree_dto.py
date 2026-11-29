"""DTOs da Árvore de Estudos RPG & Grafo de Aprendizado (Camada 2 - Clean Architecture)."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


@dataclass(slots=True, frozen=True)
class CreateStudyMapDTO:
    """Entrada para criação de um Mapa de Estudos (Árvore)."""

    title: str
    description: str | None = None
    is_public: bool = False
    parent_node_id: UUID | None = None


@dataclass(slots=True, frozen=True)
class StudyMapDTO:
    """Representação serializável de um Mapa de Estudos."""

    id: UUID
    owner_id: UUID
    title: str
    description: str | None
    is_public: bool
    parent_node_id: UUID | None
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True, frozen=True)
class CreateStudyNodeDTO:
    """Entrada para criação de um Nó da Árvore."""

    title: str
    description: str | None = None
    pos_x: float = 0.0
    pos_y: float = 0.0
    icon: str = "brain"
    theory_content: str = ""


@dataclass(slots=True, frozen=True)
class UpdateStudyNodeDTO:
    """Entrada para atualização de metadados de um Nó."""

    title: str | None = None
    description: str | None = None
    icon: str | None = None
    theory_content: str | None = None


@dataclass(slots=True, frozen=True)
class NodePositionDTO:
    """Atualização em lote das coordenadas (x, y) no Canvas."""

    node_id: UUID
    pos_x: float
    pos_y: float


@dataclass(slots=True, frozen=True)
class ConnectNodesDTO:
    """Entrada para conexão direcionada (pré-requisito) entre dois Nós."""

    source_node_id: UUID
    target_node_id: UUID
    required_level: int = 1


@dataclass(slots=True, frozen=True)
class StudyEdgeDTO:
    """Representação serializável de uma Aresta de Pré-requisito."""

    id: UUID
    map_id: UUID
    source_node_id: UUID
    target_node_id: UUID
    required_level: int = 1


class UpdateStudyEdgeDTO(BaseModel):
    """Entrada para edição de aresta de pré-requisito."""

    required_level: int = Field(default=1, ge=1, le=6)


@dataclass(slots=True, frozen=True)
class StudyNodeDTO:
    """Nó enriquecido com cálculo dinâmico de nível FSRS, desbloqueio e pendências."""

    id: UUID
    map_id: UUID
    title: str
    description: str | None
    pos_x: float
    pos_y: float
    icon: str
    effective_level: int
    is_unlocked: bool
    overdue_questions_count: int
    has_submap: bool
    materials_count: int
    questions_count: int
    theory_content: str = ""


@dataclass(slots=True, frozen=True)
class StudyGraphDTO:
    """Grafo completo da Árvore de Estudos com nós e arestas."""

    map: StudyMapDTO
    nodes: list[StudyNodeDTO]
    edges: list[StudyEdgeDTO]


@dataclass(slots=True, frozen=True)
class NodeStudyHubDTO:
    """Consolidado do Grimório/Centro de Estudo de um Nó."""

    node: StudyNodeDTO
    materials: list[dict[str, object]]
    due_questions: list[dict[str, object]]
    all_questions: list[dict[str, object]]
