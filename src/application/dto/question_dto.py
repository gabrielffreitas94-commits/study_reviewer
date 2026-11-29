"""DTOs para Perguntas Abertas com motor FSRS (Clean Architecture - Camada 2)."""

from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID


@dataclass(slots=True, frozen=True)
class CreateQuestionDTO:
    """Dados de entrada para criação de Pergunta Aberta em um Nó."""

    node_id: UUID
    prompt: str
    expected_answer: str


@dataclass(slots=True, frozen=True)
class UpdateQuestionDTO:
    """Dados de entrada para atualização de Pergunta Aberta."""

    question_id: UUID
    prompt: str
    expected_answer: str


@dataclass(slots=True, frozen=True)
class QuestionDTO:
    """Dados de saída representando uma Pergunta Aberta."""

    id: UUID
    node_id: UUID
    prompt: str
    expected_answer: str
    created_at: date


@dataclass(slots=True, frozen=True)
class DueQuestionItemDTO:
    """Item da fila de perguntas abertas vencidas para revisão FSRS."""

    question_id: UUID
    map_id: UUID
    node_id: UUID
    map_title: str
    node_title: str
    prompt: str
    expected_answer: str
    state: str
    stability: float
    difficulty: float
    current_level: int
    due_at: datetime
    preview_intervals: dict[int, str] = field(default_factory=dict)
    can_edit: bool = False


@dataclass(slots=True, frozen=True)
class ReviewQuestionInputDTO:
    """Entrada da submissão de revisão FSRS pelo estudante."""

    question_id: UUID
    rating: int
    student_answer: str | None = None
    evaluation_mode: str = "MANUAL"


@dataclass(slots=True, frozen=True)
class ReviewQuestionResultDTO:
    """Resultado processado pelo motor FSRS após a revisão da pergunta."""

    question_id: UUID
    previous_level: int
    new_level: int
    new_state: str
    new_stability: float
    new_difficulty: float
    next_review_at: datetime
    next_review_date: date
    interval_label: str
    is_promoted: bool
    is_regressed: bool
