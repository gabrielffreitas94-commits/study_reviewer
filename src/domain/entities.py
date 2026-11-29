"""Entidades de domínio puras do sistema Study Reviewer (Clean Architecture - Camada 1)."""

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from src.domain.exceptions import (
    DomainValidationError,
    InvalidEmailError,
    InvalidExpectedAnswerError,
    InvalidGoogleSubError,
    InvalidPromptError,
    MediaValidationError,
    SelfReferencingEdgeError,
)
from src.domain.fsrs import (
    RATING_NAMES,
    VALID_CARD_STATES,
    VALID_RATINGS,
    FSRSConfig,
    FSRSSchedulerService,
    FSRSState,
    parse_steps,
)

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")

ALLOWED_IMAGE_MIMES: frozenset[str] = frozenset(
    {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"}
)
ALLOWED_AUDIO_MIMES: frozenset[str] = frozenset(
    {
        "audio/mpeg",
        "audio/mp3",
        "audio/wav",
        "audio/x-wav",
        "audio/ogg",
        "audio/webm",
        "audio/mp4",
        "audio/x-m4a",
        "audio/aac",
    }
)
MAX_IMAGE_BYTES: int = 10 * 1024 * 1024
MAX_AUDIO_BYTES: int = 20 * 1024 * 1024


@dataclass(slots=True)
class User:
    """Entidade que representa um Usuário/Estudante autenticado via Google OAuth."""

    google_sub: str
    email: str
    name: str
    avatar_url: str | None = None
    id: UUID = field(default_factory=uuid4)
    created_at: date = field(default_factory=date.today)

    def __post_init__(self) -> None:
        self.google_sub = self.google_sub.strip() if self.google_sub is not None else ""
        self.email = self.email.strip().lower() if self.email is not None else ""
        self.name = self.name.strip() if self.name is not None else ""
        if self.avatar_url is not None:
            cleaned_avatar = self.avatar_url.strip()
            self.avatar_url = cleaned_avatar if cleaned_avatar else None

        if not self.google_sub:
            raise InvalidGoogleSubError("O identificador Google (sub) não pode ser vazio.")

        if not self.name or len(self.name) > 150:
            raise DomainValidationError("Nome de usuário deve ter entre 1 e 150 caracteres.")

        if not self._is_valid_email(self.email):
            raise InvalidEmailError(f"Formato de e-mail inválido: '{self.email}'.")

    @staticmethod
    def _is_valid_email(email: str) -> bool:
        return bool(EMAIL_REGEX.match(email))


@dataclass(slots=True, frozen=True)
class MediaItem:
    """Objeto de valor representando um arquivo de imagem ou áudio anexado a um flashcard."""

    key: str
    media_type: str
    mime_type: str
    filename: str
    size_bytes: int

    def __post_init__(self) -> None:
        clean_key = self.key.strip() if self.key else ""
        clean_type = self.media_type.strip().lower() if self.media_type else ""
        clean_mime = self.mime_type.strip().lower() if self.mime_type else ""
        clean_name = self.filename.strip() if self.filename else ""

        object.__setattr__(self, "key", clean_key)
        object.__setattr__(self, "media_type", clean_type)
        object.__setattr__(self, "mime_type", clean_mime)
        object.__setattr__(self, "filename", clean_name)

        if not clean_key or ".." in clean_key or clean_key.startswith("/"):
            raise MediaValidationError("Chave de mídia inválida.")
        if clean_type not in ("image", "audio"):
            raise MediaValidationError(f"Tipo de mídia não suportado: '{clean_type}'.")
        if not clean_name or len(clean_name) > 255:
            raise MediaValidationError("Nome do arquivo de mídia inválido.")
        if self.size_bytes <= 0:
            raise MediaValidationError("Tamanho do arquivo de mídia deve ser maior que zero.")

        if clean_type == "image":
            if clean_mime not in ALLOWED_IMAGE_MIMES:
                raise MediaValidationError(f"MIME type de imagem não permitido: '{clean_mime}'.")
            if self.size_bytes > MAX_IMAGE_BYTES:
                raise MediaValidationError("Imagem excede o limite máximo de 10 MB.")
        else:
            if clean_mime not in ALLOWED_AUDIO_MIMES:
                raise MediaValidationError(f"MIME type de áudio não permitido: '{clean_mime}'.")
            if self.size_bytes > MAX_AUDIO_BYTES:
                raise MediaValidationError("Áudio excede o limite máximo de 20 MB.")


@dataclass(slots=True)
class Deck:
    """Entidade representando um Baralho ou Sub-baralho estilo Anki com configurações FSRS."""

    owner_id: UUID
    name: str
    parent_id: UUID | None = None
    description: str | None = None
    new_cards_per_day: int = 20
    max_reviews_per_day: int = 200
    desired_retention: float = 0.90
    learning_steps: str = "1,10"
    relearning_steps: str = "10"
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        self.name = self.name.strip() if self.name is not None else ""
        if self.description is not None:
            cleaned_desc = self.description.strip()
            self.description = cleaned_desc if cleaned_desc else None

        if not self.name or len(self.name) > 150:
            raise DomainValidationError("Nome do baralho deve ter entre 1 e 150 caracteres.")
        if self.parent_id is not None and self.parent_id == self.id:
            raise DomainValidationError("Um baralho não pode ser pai de si mesmo.")
        if not (0 <= self.new_cards_per_day <= 9999):
            raise DomainValidationError(
                "Limite de novos cartões por dia deve estar entre 0 e 9999."
            )
        if not (0 <= self.max_reviews_per_day <= 9999):
            raise DomainValidationError("Limite de revisões por dia deve estar entre 0 e 9999.")
        if not (0.70 <= self.desired_retention <= 0.97):
            raise DomainValidationError("Retenção alvo FSRS deve estar entre 0.70 e 0.97.")

        parsed_learn = parse_steps(self.learning_steps)
        parsed_relearn = parse_steps(self.relearning_steps)
        self.learning_steps = ",".join(str(x) for x in parsed_learn)
        self.relearning_steps = ",".join(str(x) for x in parsed_relearn)

    def fsrs_config(self) -> FSRSConfig:
        """Retorna a configuração FSRS derivada deste baralho."""
        return FSRSConfig.from_strings(
            desired_retention=self.desired_retention,
            learning_steps=self.learning_steps,
            relearning_steps=self.relearning_steps,
        )


@dataclass(slots=True)
class Flashcard:
    """Entidade de Flashcard (Básico Frente/Verso) com suporte a mídias e estado FSRS."""

    deck_id: UUID
    owner_id: UUID
    front_text: str = ""
    back_text: str = ""
    front_media: tuple[MediaItem, ...] = ()
    back_media: tuple[MediaItem, ...] = ()
    tags: tuple[str, ...] = ()
    autoplay_audio: bool = True
    is_suspended: bool = False
    state: str = "NEW"
    stability: float = 0.0
    difficulty: float = 0.0
    due_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_reviewed_at: datetime | None = None
    reps: int = 0
    lapses: int = 0
    step_index: int = 0
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        self.front_text = self.front_text.strip() if self.front_text is not None else ""
        self.back_text = self.back_text.strip() if self.back_text is not None else ""
        self.front_media = tuple(self.front_media or ())
        self.back_media = tuple(self.back_media or ())

        normalized_tags: list[str] = []
        seen_tags: set[str] = set()
        for raw_tag in self.tags or ():
            clean_tag = str(raw_tag).strip()
            if clean_tag and clean_tag.lower() not in seen_tags:
                if len(clean_tag) > 50:
                    raise DomainValidationError("Cada tag pode ter no máximo 50 caracteres.")
                seen_tags.add(clean_tag.lower())
                normalized_tags.append(clean_tag)
        if len(normalized_tags) > 20:
            raise DomainValidationError("Um flashcard pode possuir no máximo 20 tags.")
        self.tags = tuple(normalized_tags)

        if not self.front_text and not self.front_media:
            raise DomainValidationError(
                "A frente do flashcard deve conter texto ou ao menos uma mídia (imagem/áudio)."
            )
        if not self.back_text and not self.back_media:
            raise DomainValidationError(
                "O verso do flashcard deve conter texto ou ao menos uma mídia (imagem/áudio)."
            )
        if len(self.front_text) > 10_000:
            raise DomainValidationError("Texto da frente deve ter no máximo 10.000 caracteres.")
        if len(self.back_text) > 10_000:
            raise DomainValidationError("Texto do verso deve ter no máximo 10.000 caracteres.")
        if len(self.front_media) > 10 or len(self.back_media) > 10:
            raise DomainValidationError("Máximo de 10 mídias por face do flashcard.")

        # Valida invariantes FSRS
        self.fsrs_state()

    def fsrs_state(self) -> FSRSState:
        """Projeta o estado FSRS atual deste flashcard."""
        return FSRSState(
            state=self.state,
            stability=self.stability,
            difficulty=self.difficulty,
            due_at=self.due_at,
            last_reviewed_at=self.last_reviewed_at,
            reps=self.reps,
            lapses=self.lapses,
            step_index=self.step_index,
        )

    def apply_fsrs_state(self, new_state: FSRSState) -> None:
        """Aplica o novo estado calculado pelo FSRSSchedulerService."""
        self.state = new_state.state
        self.stability = new_state.stability
        self.difficulty = new_state.difficulty
        self.due_at = new_state.due_at
        self.last_reviewed_at = new_state.last_reviewed_at
        self.reps = new_state.reps
        self.lapses = new_state.lapses
        self.step_index = new_state.step_index
        self.updated_at = datetime.now(UTC)

    def update_content(
        self,
        front_text: str,
        back_text: str,
        front_media: tuple[MediaItem, ...] | None = None,
        back_media: tuple[MediaItem, ...] | None = None,
        tags: tuple[str, ...] | None = None,
        autoplay_audio: bool | None = None,
    ) -> None:
        """Atualiza conteúdo, mídias e tags do flashcard mantendo invariantes de domínio."""
        self.front_text = front_text
        self.back_text = back_text
        if front_media is not None:
            self.front_media = tuple(front_media)
        if back_media is not None:
            self.back_media = tuple(back_media)
        if tags is not None:
            self.tags = tuple(tags)
        if autoplay_audio is not None:
            self.autoplay_audio = autoplay_audio
        self.updated_at = datetime.now(UTC)
        self.__post_init__()

    @property
    def mastery_level(self) -> int:
        """Retorna nível derivado 0..6 com base na estabilidade FSRS."""
        return FSRSSchedulerService.derive_mastery_level(self.state, self.stability)

    @property
    def is_mature(self) -> bool:
        """Retorna True se o cartão atingiu maturidade Anki (estabilidade >= 21 dias)."""
        return self.state == "REVIEW" and self.stability >= 21.0


@dataclass(slots=True)
class Question:
    """Entidade que representa uma Pergunta Aberta ancorada a um Nó da Árvore RPG."""

    owner_id: UUID
    node_id: UUID
    prompt: str
    expected_answer: str
    id: UUID = field(default_factory=uuid4)
    created_at: date = field(default_factory=date.today)

    def __post_init__(self) -> None:
        self.prompt = self.prompt.strip() if self.prompt is not None else ""
        self.expected_answer = (
            self.expected_answer.strip() if self.expected_answer is not None else ""
        )
        if not self.prompt or len(self.prompt) > 10_000:
            raise InvalidPromptError("Enunciado deve ter entre 1 e 10.000 caracteres.")
        if not self.expected_answer or len(self.expected_answer) > 10_000:
            raise InvalidExpectedAnswerError("Gabarito deve ter entre 1 e 10.000 caracteres.")


@dataclass(slots=True)
class UserQuestionProgress:
    """Progresso individual de um Estudante em uma Pergunta Aberta sob motor FSRS."""

    user_id: UUID
    question_id: UUID
    state: str = "NEW"
    stability: float = 0.0
    difficulty: float = 0.0
    due_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_reviewed_at: datetime | None = None
    reps: int = 0
    lapses: int = 0
    step_index: int = 0
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        self.fsrs_state()

    def fsrs_state(self) -> FSRSState:
        """Projeta o estado FSRS atual desta questão."""
        return FSRSState(
            state=self.state,
            stability=self.stability,
            difficulty=self.difficulty,
            due_at=self.due_at,
            last_reviewed_at=self.last_reviewed_at,
            reps=self.reps,
            lapses=self.lapses,
            step_index=self.step_index,
        )

    def apply_fsrs_state(self, new_state: FSRSState) -> None:
        """Aplica a transição calculada pelo FSRSSchedulerService preservando invariantes."""
        self.state = new_state.state
        self.stability = new_state.stability
        self.difficulty = new_state.difficulty
        self.due_at = new_state.due_at
        self.last_reviewed_at = new_state.last_reviewed_at
        self.reps = new_state.reps
        self.lapses = new_state.lapses
        self.step_index = new_state.step_index

    @property
    def current_level(self) -> int:
        """Deriva nível de maestria 0..6 pela estabilidade FSRS."""
        return FSRSSchedulerService.derive_mastery_level(self.state, self.stability)

    @property
    def next_review_date(self) -> date:
        """Retorna a data de calendário da próxima revisão agendada."""
        return self.due_at.date()


@dataclass(slots=True, frozen=True)
class ReviewAuditLog:
    """Entidade indelével representando uma revisão FSRS (Flashcard ou Pergunta Aberta).

    Preserva snapshot textual congelado e estado FSRS completo (para auditoria e Undo).
    """

    user_id: UUID | None
    item_type: str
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
    due_before: datetime
    due_after: datetime
    reps_before: int = 0
    lapses_before: int = 0
    step_before: int = 0
    level_before: int = 0
    level_after: int = 0
    flashcard_id: UUID | None = None
    question_id: UUID | None = None
    deck_id: UUID | None = None
    map_id: UUID | None = None
    node_id: UUID | None = None
    evaluation_mode: str = "ANKI_FSRS"
    student_answer: str | None = None
    is_undone: bool = False
    logged_at: datetime | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if self.item_type not in ("FLASHCARD", "QUESTION"):
            raise DomainValidationError(f"Tipo de item inválido para auditoria: {self.item_type}")
        if self.rating not in VALID_RATINGS:
            raise DomainValidationError(f"Rating FSRS inválido: {self.rating}")
        if self.state_before not in VALID_CARD_STATES or self.state_after not in VALID_CARD_STATES:
            raise DomainValidationError("Estado FSRS inválido no registro de auditoria.")
        if not (0 <= self.level_before <= 6) or not (0 <= self.level_after <= 6):
            raise DomainValidationError("Nível derivado deve estar entre 0 e 6.")
        if not self.historical_collection_name or not self.historical_collection_name.strip():
            raise DomainValidationError("O nome histórico da coleção/baralho não pode ser vazio.")
        if not self.historical_topic_name or not self.historical_topic_name.strip():
            raise DomainValidationError("O nome histórico do tópico/item não pode ser vazio.")
        if self.evaluation_mode not in ("ANKI_FSRS", "MANUAL", "WRITTEN_SELF_REVIEW"):
            raise DomainValidationError(f"Modo de avaliação inválido: {self.evaluation_mode}")

    @property
    def is_promoted(self) -> bool:
        return self.level_after > self.level_before or self.stability_after > self.stability_before

    @property
    def is_regressed(self) -> bool:
        return self.rating == 1 or self.level_after < self.level_before

    @property
    def rating_label(self) -> str:
        return RATING_NAMES[self.rating]


@dataclass(slots=True)
class KnowledgeSource:
    """Entidade que representa um material/fonte de conhecimento local vinculado a um Nó."""

    owner_id: UUID
    node_id: UUID
    title: str
    content_type: str = "TEXT"
    char_count: int = 0
    raw_text: str = ""
    id: UUID = field(default_factory=uuid4)
    created_at: date = field(default_factory=date.today)

    def __post_init__(self) -> None:
        self.title = self.title.strip() if self.title is not None else ""
        self.content_type = self.content_type or "TEXT"
        self.raw_text = self.raw_text.strip() if self.raw_text else ""
        if len(self.title) < 2 or len(self.title) > 200:
            raise DomainValidationError("Título do material deve ter entre 2 e 200 caracteres.")
        if self.char_count < 0:
            raise DomainValidationError("char_count não pode ser negativo.")


# --- Árvore de Estudos RPG & Grafo de Aprendizado ---


@dataclass(slots=True)
class StudyMap:
    """Entidade que representa um Mapa de Estudos (Árvore de Talentos RPG)."""

    owner_id: UUID
    title: str
    description: str | None = None
    is_public: bool = False
    parent_node_id: UUID | None = None
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        self.title = self.title.strip() if self.title is not None else ""
        if self.description is not None:
            cleaned = self.description.strip()
            self.description = cleaned if cleaned else None

        if not self.title:
            raise DomainValidationError("Título do mapa de estudo não pode ser vazio.")
        if len(self.title) > 200:
            raise DomainValidationError(
                "Título do mapa de estudo deve ter entre 1 e 200 caracteres."
            )

    @property
    def is_submap(self) -> bool:
        return self.parent_node_id is not None


@dataclass(slots=True)
class StudyNode:
    """Entidade que representa um Nó individual da Árvore de Estudos."""

    map_id: UUID
    title: str
    description: str | None = None
    theory_content: str = ""
    pos_x: float = 0.0
    pos_y: float = 0.0
    icon: str = "brain"
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        self.title = self.title.strip() if self.title is not None else ""
        if self.description is not None:
            cleaned = self.description.strip()
            self.description = cleaned if cleaned else None
        self.theory_content = self.theory_content.strip() if self.theory_content else ""
        self.icon = self.icon.strip() if self.icon else "brain"

        if not self.title:
            raise DomainValidationError("Título do nó de estudo não pode ser vazio.")
        if len(self.title) > 150:
            raise DomainValidationError("Título do nó de estudo deve ter entre 1 e 150 caracteres.")

    def update_position(self, x: float, y: float) -> None:
        self.pos_x = float(x)
        self.pos_y = float(y)
        self.updated_at = datetime.now(UTC)

    def update_theory(self, content: str) -> None:
        self.theory_content = content.strip() if content else ""
        self.updated_at = datetime.now(UTC)


@dataclass(slots=True)
class StudyEdge:
    """Entidade que representa uma Aresta de Pré-requisito (Grafo Dirigido)."""

    map_id: UUID
    source_node_id: UUID
    target_node_id: UUID
    required_level: int = 1
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        if self.source_node_id == self.target_node_id:
            raise SelfReferencingEdgeError("Um nó não pode ter dependência de si mesmo.")
        if self.required_level < 1:
            raise DomainValidationError("required_level deve ser maior ou igual a 1.")


@dataclass(slots=True)
class UserNodeProgress:
    """Value Object / Estado de Progresso do Estudante em um Nó da Árvore."""

    user_id: UUID
    node_id: UUID
    effective_level: int = 0
    is_unlocked: bool = False
    overdue_questions_count: int = 0
    last_evaluated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        if not (0 <= self.effective_level <= 6):
            raise DomainValidationError("Nível efetivo deve estar entre 0 e 6.")
        if self.overdue_questions_count < 0:
            raise DomainValidationError("Contagem de perguntas vencidas não pode ser negativa.")
