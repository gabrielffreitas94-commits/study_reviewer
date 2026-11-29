"""DTOs para Flashcards estilo Anki com Mídias e Motor FSRS-4.5."""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class MediaItemInputDTO:
    """Metadado de mídia pré-carregada no bucket/disco para vínculo ao cartão."""

    key: str
    media_type: str
    mime_type: str
    filename: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class MediaItemOutputDTO:
    """Representação de saída de imagem/áudio com URL assinada para renderização."""

    key: str
    media_type: str
    mime_type: str
    filename: str
    size_bytes: int
    url: str


@dataclass(frozen=True, slots=True)
class CreateFlashcardDTO:
    """Entrada para criação unitária de Flashcard Frente/Verso."""

    deck_id: UUID
    front_text: str = ""
    back_text: str = ""
    front_media: list[MediaItemInputDTO] = field(default_factory=list)
    back_media: list[MediaItemInputDTO] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    autoplay_audio: bool = True


@dataclass(frozen=True, slots=True)
class UpdateFlashcardDTO:
    """Entrada para edição de conteúdo, baralho ou suspensão de Flashcard."""

    deck_id: UUID | None = None
    front_text: str = ""
    back_text: str = ""
    front_media: list[MediaItemInputDTO] | None = None
    back_media: list[MediaItemInputDTO] | None = None
    tags: list[str] | None = None
    autoplay_audio: bool | None = None
    is_suspended: bool | None = None


@dataclass(frozen=True, slots=True)
class BatchFlashcardItemDTO:
    """Item individual de criação em lote."""

    front_text: str
    back_text: str
    tags: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class BatchCreateFlashcardsDTO:
    """Entrada para criação em lote por lista estruturada ou CSV/TSV."""

    deck_id: UUID
    items: list[BatchFlashcardItemDTO] = field(default_factory=list)
    csv_text: str | None = None


@dataclass(frozen=True, slots=True)
class FlashcardDTO:
    """Representação serializável completa de um Flashcard com URLs assinadas."""

    id: UUID
    deck_id: UUID
    deck_name: str
    owner_id: UUID
    front_text: str
    back_text: str
    front_media: list[MediaItemOutputDTO]
    back_media: list[MediaItemOutputDTO]
    tags: list[str]
    autoplay_audio: bool
    is_suspended: bool
    state: str
    stability: float
    difficulty: float
    due_at: datetime
    last_reviewed_at: datetime | None
    reps: int
    lapses: int
    step_index: int
    mastery_level: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class StudyQueueCountsDTO:
    """Contadores restantes da sessão atual no estilo Anki (Azul, Laranja, Verde)."""

    new_count: int
    learning_count: int
    review_count: int
    total_due: int


@dataclass(frozen=True, slots=True)
class NextDueFlashcardDTO:
    """Próximo cartão da fila FSRS com previsões de intervalo nos 4 botões."""

    card: FlashcardDTO | None
    preview_intervals: dict[int, str]
    counts: StudyQueueCountsDTO
    can_undo: bool
    deck_name: str
    next_due_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ReviewFlashcardInputDTO:
    """Entrada de revisão FSRS de um Flashcard (1=Errei..4=Fácil)."""

    flashcard_id: UUID
    rating: int


@dataclass(frozen=True, slots=True)
class ReviewFlashcardResultDTO:
    """Resultado processado da revisão FSRS de um Flashcard."""

    flashcard_id: UUID
    rating: int
    state_before: str
    state_after: str
    stability_before: float
    stability_after: float
    difficulty_after: float
    due_at: datetime
    interval_label: str
    mastery_level: int


@dataclass(frozen=True, slots=True)
class UndoFlashcardReviewResultDTO:
    """Resultado do Undo restaurando o estado FSRS exato anterior ao erro."""

    flashcard_id: UUID
    restored_state: str
    restored_due_at: datetime
    undone_log_id: UUID


@dataclass(frozen=True, slots=True)
class ApkgImportResultDTO:
    """Relatório consolidado após importação de pacote Anki (.apkg)."""

    package_filename: str
    decks_created: int
    cards_imported: int
    cards_skipped: int
    media_uploaded: int
    root_deck_id: UUID | None
    warnings: list[str] = field(default_factory=list)
