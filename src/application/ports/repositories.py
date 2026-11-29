"""Contratos de repositórios (Portas de Saída - Clean Architecture - Camada 2)."""

from collections.abc import Iterator
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from src.application.dto.question_dto import DueQuestionItemDTO
from src.domain.entities import (
    Deck,
    Flashcard,
    KnowledgeSource,
    Question,
    ReviewAuditLog,
    StudyEdge,
    StudyMap,
    StudyNode,
    User,
    UserQuestionProgress,
)


class IUserRepository(Protocol):
    """Porta de persistência para Usuários."""

    def save(self, user: User) -> None:
        """Persiste ou atualiza um usuário."""
        ...

    def get_by_id(self, user_id: UUID) -> User | None:
        """Busca um usuário pelo seu UUID primário."""
        ...

    def get_by_google_sub(self, google_sub: str) -> User | None:
        """Busca um usuário pelo seu identificador Google sub."""
        ...

    def get_by_email(self, email: str) -> User | None:
        """Busca um usuário pelo seu endereço de e-mail."""
        ...

    def delete(self, user_id: UUID) -> None:
        """Remove um usuário pelo seu identificador único."""
        ...


class IDeckRepository(Protocol):
    """Porta de persistência para Baralhos e Sub-baralhos de Flashcards."""

    def save(self, deck: Deck) -> Deck:
        """Persiste ou atualiza um baralho."""
        ...

    def get_by_id(self, deck_id: UUID) -> Deck | None:
        """Busca um baralho pelo seu UUID."""
        ...

    def list_by_owner(self, owner_id: UUID) -> list[Deck]:
        """Lista todos os baralhos do usuário."""
        ...

    def get_descendant_ids(self, owner_id: UUID, deck_id: UUID) -> list[UUID]:
        """Retorna [deck_id] seguido pelos UUIDs de todos os sub-baralhos descendentes."""
        ...

    def exists_sibling_by_name(
        self,
        owner_id: UUID,
        parent_id: UUID | None,
        name: str,
        exclude_id: UUID | None = None,
    ) -> bool:
        """Verifica existência de baralho irmão com mesmo nome (case-insensitive)."""
        ...

    def delete(self, deck_id: UUID) -> None:
        """Remove o baralho e seus sub-baralhos/cartões em cascata."""
        ...


class IFlashcardRepository(Protocol):
    """Porta de persistência para Flashcards com agendamento FSRS."""

    def save(self, flashcard: Flashcard) -> Flashcard:
        """Persiste ou atualiza um único flashcard."""
        ...

    def save_all(self, flashcards: list[Flashcard]) -> list[Flashcard]:
        """Persiste em lote uma lista de flashcards."""
        ...

    def get_by_id(self, flashcard_id: UUID) -> Flashcard | None:
        """Busca um flashcard pelo seu UUID."""
        ...

    def delete(self, flashcard_id: UUID) -> None:
        """Exclui permanentemente um flashcard."""
        ...

    def list_by_owner(self, owner_id: UUID) -> list[Flashcard]:
        """Lista todos os flashcards do usuário."""
        ...

    def list_by_deck_ids(
        self,
        owner_id: UUID,
        deck_ids: list[UUID],
        state: str | None = None,
        suspended: bool | None = None,
        query: str | None = None,
        tag: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[Flashcard]:
        """Lista e filtra flashcards de uma lista de baralhos."""
        ...

    def count_stats_by_deck(self, owner_id: UUID, now: datetime) -> dict[UUID, dict[str, int]]:
        """Retorna contagens (new, learning, review, total, suspended) por deck_id."""
        ...

    def get_study_candidates(
        self, owner_id: UUID, deck_ids: list[UUID], learn_ahead_cutoff: datetime
    ) -> list[Flashcard]:
        """Retorna cartões ativos elegíveis para estudo na sessão atual."""
        ...


class IQuestionRepository(Protocol):
    """Porta de persistência para Perguntas Abertas vinculadas a Nós RPG."""

    def save(self, question: Question) -> None:
        """Persiste ou atualiza uma pergunta."""
        ...

    def get_by_id(self, question_id: UUID) -> Question | None:
        """Busca uma pergunta pelo seu UUID primário."""
        ...

    def list_by_node(self, node_id: UUID) -> list[Question]:
        """Lista todas as perguntas vinculadas a um nó da árvore."""
        ...

    def list_by_owner(self, owner_id: UUID) -> list[Question]:
        """Lista todas as perguntas pertencentes ao usuário."""
        ...

    def delete(self, question_id: UUID) -> None:
        """Exclui permanentemente uma pergunta."""
        ...


class IQuestionProgressRepository(Protocol):
    """Porta de persistência para o Progresso FSRS de Perguntas Abertas."""

    def save(self, progress: UserQuestionProgress) -> None:
        """Persiste ou atualiza o progresso individual de uma pergunta."""
        ...

    def get_by_user_and_question(
        self, user_id: UUID, question_id: UUID
    ) -> UserQuestionProgress | None:
        """Busca o progresso para a combinação usuário + pergunta."""
        ...

    def get_due_questions(
        self,
        user_id: UUID,
        now: datetime,
        learn_ahead_cutoff: datetime,
        map_id: UUID | None = None,
        node_id: UUID | None = None,
        limit: int = 50,
    ) -> list[DueQuestionItemDTO]:
        """Retorna a fila de perguntas pendentes ordenadas por prioridade Anki."""
        ...

    def count_due_questions(
        self, user_id: UUID, now: datetime, learn_ahead_cutoff: datetime | None = None
    ) -> int:
        """Retorna o total de perguntas vencidas para o badge dinâmico."""
        ...

    def get_next_review_date(self, user_id: UUID, now: datetime) -> datetime | None:
        """Retorna o próximo vencimento futuro mais próximo."""
        ...

    def initialize_progress_for_questions(
        self, user_id: UUID, question_ids: list[UUID], initial_due: datetime
    ) -> None:
        """Inicializa em lote o progresso FSRS de perguntas (ON CONFLICT DO NOTHING)."""
        ...

    def list_by_user(self, user_id: UUID) -> list[UserQuestionProgress]:
        """Lista todos os registros de progresso FSRS de um estudante."""
        ...

    def get_by_questions(
        self, user_id: UUID, question_ids: list[UUID]
    ) -> dict[UUID, UserQuestionProgress]:
        """Retorna mapa question_id -> UserQuestionProgress."""
        ...


class IReviewAuditRepository(Protocol):
    """Porta de persistência para Auditoria Histórica e Undo FSRS."""

    def save(self, log: ReviewAuditLog) -> None:
        """Persiste um registro de auditoria FSRS."""
        ...

    def list_by_user(
        self,
        user_id: UUID,
        limit: int = 50,
        offset: int = 0,
        item_type: str | None = None,
        deck_id: UUID | None = None,
        map_id: UUID | None = None,
    ) -> list[ReviewAuditLog]:
        """Retorna logs ativos paginados do estudante."""
        ...

    def count_by_user(
        self,
        user_id: UUID,
        item_type: str | None = None,
        deck_id: UUID | None = None,
        map_id: UUID | None = None,
    ) -> int:
        """Retorna o total de revisões ativas (não desfeitas)."""
        ...

    def get_all_by_user(self, user_id: UUID) -> list[ReviewAuditLog]:
        """Retorna todos os logs do estudante."""
        ...

    def stream_by_user(self, user_id: UUID, chunk_size: int = 1000) -> Iterator[ReviewAuditLog]:
        """Retorna gerador de logs para exportação em streaming."""
        ...

    def get_active_dates_count(self, user_id: UUID) -> int:
        """Retorna a contagem de datas distintas com revisões ativas."""
        ...

    def count_today_flashcard_reviews_by_deck(
        self, user_id: UUID, review_date: date
    ) -> dict[UUID, tuple[int, int]]:
        """Retorna {deck_id: (novos_estudados_hoje, revisoes_hoje)} para cotas diárias."""
        ...

    def get_last_undoable_flashcard_review(
        self, user_id: UUID, deck_ids: list[UUID] | None = None
    ) -> ReviewAuditLog | None:
        """Retorna a última revisão de flashcard elegível para Undo."""
        ...

    def mark_undone(self, log_id: UUID) -> None:
        """Marca um log de revisão como desfeito (is_undone=True)."""
        ...


class IUnitOfWork(Protocol):
    """Porta para controle transacional ACID atômico."""

    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class IClockService(Protocol):
    """Porta para serviços temporais desacoplados para facilidade de testes."""

    def today(self) -> date: ...

    def now(self) -> datetime: ...


class IKnowledgeSourceRepository(Protocol):
    """Porta de persistência para Fontes de Conhecimento vinculadas a Nós."""

    def save(self, source: KnowledgeSource) -> KnowledgeSource: ...

    def get_by_id(self, source_id: UUID) -> KnowledgeSource | None: ...

    def list_by_node(self, node_id: UUID) -> list[KnowledgeSource]: ...

    def delete(self, source_id: UUID) -> bool: ...


class IStudyMapRepository(Protocol):
    """Porta de persistência para Mapas de Estudo RPG."""

    def get_by_id(self, map_id: UUID) -> StudyMap | None: ...

    def list_by_owner(self, owner_id: UUID) -> list[StudyMap]: ...

    def save(self, study_map: StudyMap) -> StudyMap: ...

    def delete(self, map_id: UUID) -> None: ...


class IStudyNodeRepository(Protocol):
    """Porta de persistência para Nós da Árvore de Estudos."""

    def get_by_id(self, node_id: UUID) -> StudyNode | None: ...

    def list_by_map(self, map_id: UUID) -> list[StudyNode]: ...

    def save(self, node: StudyNode) -> StudyNode: ...

    def update_positions_batch(self, positions: list[tuple[UUID, float, float]]) -> None: ...

    def delete(self, node_id: UUID) -> None: ...


class IStudyEdgeRepository(Protocol):
    """Porta de persistência para Arestas de Pré-requisito (Grafo Dirigido)."""

    def list_by_map(self, map_id: UUID) -> list[StudyEdge]: ...

    def get_by_id(self, edge_id: UUID) -> StudyEdge | None: ...

    def save(self, edge: StudyEdge) -> StudyEdge: ...

    def update(self, edge: StudyEdge) -> StudyEdge: ...

    def update_edge(self, edge: StudyEdge) -> StudyEdge: ...

    def delete(self, edge_id: UUID) -> None: ...
