"""DTOs para Baralhos Hierárquicos estilo Anki (Clean Architecture - Camada 2)."""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class CreateDeckDTO:
    """Entrada para criação de baralho ou caminho hierárquico 'Pai::Filho'."""

    name: str
    parent_id: UUID | None = None
    description: str | None = None
    new_cards_per_day: int = 20
    max_reviews_per_day: int = 200
    desired_retention: float = 0.90
    learning_steps: str = "1,10"
    relearning_steps: str = "10"


@dataclass(frozen=True, slots=True)
class UpdateDeckDTO:
    """Entrada para edição de configurações FSRS e hierarquia de um baralho."""

    name: str | None = None
    parent_id: UUID | None = None
    update_parent: bool = False
    description: str | None = None
    new_cards_per_day: int | None = None
    max_reviews_per_day: int | None = None
    desired_retention: float | None = None
    learning_steps: str | None = None
    relearning_steps: str | None = None


@dataclass(frozen=True, slots=True)
class DeckDTO:
    """Representação serializável simples de um baralho."""

    id: UUID
    owner_id: UUID
    parent_id: UUID | None
    name: str
    full_name: str
    description: str | None
    new_cards_per_day: int
    max_reviews_per_day: int
    desired_retention: float
    learning_steps: str
    relearning_steps: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class DeckTreeNodeDTO:
    """Nó da árvore de baralhos Anki com contadores agregados (Novos, Aprendendo, Revisar)."""

    id: UUID
    owner_id: UUID
    parent_id: UUID | None
    name: str
    full_name: str
    depth: int
    description: str | None
    new_cards_per_day: int
    max_reviews_per_day: int
    desired_retention: float
    learning_steps: str
    relearning_steps: str
    new_count: int
    learning_count: int
    review_count: int
    due_today_count: int
    total_cards: int
    suspended_count: int
    children: list["DeckTreeNodeDTO"] = field(default_factory=list)
