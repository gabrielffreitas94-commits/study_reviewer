"""DTOs de Analytics FSRS Unificados, Auditoria Histórica e Portabilidade LGPD."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID


@dataclass(slots=True, frozen=True)
class CollectionPerformanceDTO:
    """Desempenho FSRS agregado por Baralho (Flashcards) ou Árvore RPG (Questões)."""

    collection_name: str
    total_reviews: int
    passed_reviews: int
    retention_rate: float


@dataclass(slots=True, frozen=True)
class DailyMatureDataPointDTO:
    """Ponto da curva evolutiva de itens consolidados em Retenção Madura (>= 21d)."""

    date: date
    mature_count: int


@dataclass(slots=True, frozen=True)
class DailyActivityDataPointDTO:
    """Ponto da série temporal de revisões executadas por dia."""

    date: date
    reviews_count: int


@dataclass(slots=True, frozen=True)
class ForecastDayDTO:
    """Previsão de carga de revisões vencendo nos próximos dias."""

    date: date
    due_count: int


@dataclass(slots=True, frozen=True)
class UserStatisticsDTO:
    """KPIs unificados FSRS-4.5 (Flashcards + Perguntas Abertas)."""

    true_retention_rate: float
    mature_items_count: int
    young_items_count: int
    new_items_count: int
    flashcards_mature_count: int
    questions_mature_count: int
    total_reviews_count: int
    active_days_count: int
    srs_distribution: dict[int, int]
    forecast_next_7_days: list[ForecastDayDTO]
    collection_performances: list[CollectionPerformanceDTO]
    mature_evolution_timeline: list[DailyMatureDataPointDTO]
    reviews_activity_timeline: list[DailyActivityDataPointDTO]


@dataclass(slots=True, frozen=True)
class ReviewAuditLogDTO:
    """DTO de visualização de uma revisão FSRS histórica na tabela de auditoria."""

    id: UUID
    item_type: str
    flashcard_id: UUID | None
    question_id: UUID | None
    deck_id: UUID | None
    map_id: UUID | None
    node_id: UUID | None
    historical_collection_name: str
    historical_topic_name: str
    review_date: date
    rating: int
    state_before: str
    state_after: str
    stability_before: float
    stability_after: float
    difficulty_before: float
    difficulty_after: float
    level_before: int
    level_after: int
    is_promoted: bool
    is_regressed: bool
    evaluation_mode: str
    logged_at: datetime | None


@dataclass(slots=True, frozen=True)
class PaginatedAuditLogsDTO:
    """Resposta paginada do histórico indelével de revisões FSRS."""

    items: list[ReviewAuditLogDTO]
    page: int
    page_size: int
    total_items: int
    total_pages: int


@dataclass(slots=True, frozen=True)
class ExportDataChunkDTO:
    """Stream de exportação de dados pessoais LGPD em CSV ou JSON."""

    filename: str
    media_type: str
    content: Iterator[str]
