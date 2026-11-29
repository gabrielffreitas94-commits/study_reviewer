"""Modelos ORM do SQLAlchemy 2.0 para persistência relacional (Camada 3 - Adaptadores)."""

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infrastructure.database import Base


class UserModel(Base):
    """Tabela de Usuários autenticados via Google OAuth."""

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    google_sub: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    avatar_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)

    decks: Mapped[list["DeckModel"]] = relationship(
        "DeckModel", back_populates="owner", cascade="all, delete-orphan", lazy="selectin"
    )
    study_maps: Mapped[list["StudyMapModel"]] = relationship(
        "StudyMapModel", back_populates="owner", cascade="all, delete-orphan", lazy="selectin"
    )


class DeckModel(Base):
    """Tabela de Baralhos e Sub-baralhos estilo Anki com configurações FSRS."""

    __tablename__ = "decks"
    __table_args__ = (
        UniqueConstraint("owner_id", "parent_id", "name", name="uq_deck_owner_parent_name"),
        Index("ix_decks_owner_parent", "owner_id", "parent_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("decks.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_cards_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    max_reviews_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    desired_retention: Mapped[float] = mapped_column(Float, nullable=False, default=0.90)
    learning_steps: Mapped[str] = mapped_column(String(50), nullable=False, default="1,10")
    relearning_steps: Mapped[str] = mapped_column(String(50), nullable=False, default="10")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    owner: Mapped["UserModel"] = relationship("UserModel", back_populates="decks")
    flashcards: Mapped[list["FlashcardModel"]] = relationship(
        "FlashcardModel", back_populates="deck", cascade="all, delete-orphan"
    )


class FlashcardModel(Base):
    """Tabela de Flashcards Básicos (Frente/Verso com mídias e estado FSRS)."""

    __tablename__ = "flashcards"
    __table_args__ = (
        Index(
            "ix_flashcards_study_queue",
            "owner_id",
            "deck_id",
            "is_suspended",
            "state",
            "due_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    deck_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("decks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    front_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    back_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    front_media: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    back_media: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    autoplay_audio: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_suspended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="NEW", index=True)
    stability: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    difficulty: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
    last_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lapses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    deck: Mapped["DeckModel"] = relationship("DeckModel", back_populates="flashcards")


class StudyMapModel(Base):
    """Tabela de Mapas de Estudo (Árvores de Conhecimento RPG)."""

    __tablename__ = "study_maps"
    __table_args__ = (
        Index("ix_study_maps_owner_public", "owner_id", "is_public"),
        Index("ix_study_maps_parent_node", "parent_node_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    parent_node_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("study_nodes.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    owner: Mapped["UserModel"] = relationship("UserModel", back_populates="study_maps")
    nodes: Mapped[list["StudyNodeModel"]] = relationship(
        "StudyNodeModel",
        back_populates="map",
        cascade="all, delete-orphan",
        lazy="selectin",
        foreign_keys="StudyNodeModel.map_id",
    )
    edges: Mapped[list["StudyEdgeModel"]] = relationship(
        "StudyEdgeModel",
        back_populates="map",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class StudyNodeModel(Base):
    """Tabela de Nós da Árvore de Conhecimento RPG."""

    __tablename__ = "study_nodes"
    __table_args__ = (Index("ix_study_nodes_map", "map_id"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    map_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("study_maps.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    theory_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    pos_x: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    pos_y: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    icon: Mapped[str] = mapped_column(String(50), nullable=False, default="brain")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    map: Mapped["StudyMapModel"] = relationship(
        "StudyMapModel",
        back_populates="nodes",
        foreign_keys=[map_id],
    )
    questions: Mapped[list["QuestionModel"]] = relationship(
        "QuestionModel", back_populates="node", cascade="all, delete-orphan"
    )
    knowledge_sources: Mapped[list["KnowledgeSourceModel"]] = relationship(
        "KnowledgeSourceModel", back_populates="node", cascade="all, delete-orphan"
    )


class StudyEdgeModel(Base):
    """Tabela de Arestas de Pré-requisito (Grafo Dirigido)."""

    __tablename__ = "study_edges"
    __table_args__ = (
        Index("ix_study_edges_map", "map_id"),
        Index("ix_study_edges_source", "source_node_id"),
        Index("ix_study_edges_target", "target_node_id"),
        UniqueConstraint("map_id", "source_node_id", "target_node_id", name="uq_study_edge"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    map_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("study_maps.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_node_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("study_nodes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_node_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("study_nodes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    required_level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    map: Mapped["StudyMapModel"] = relationship("StudyMapModel", back_populates="edges")


class KnowledgeSourceModel(Base):
    """Tabela de Materiais Didáticos vinculados diretamente a um Nó."""

    __tablename__ = "knowledge_sources"
    __table_args__ = (Index("ix_knowledge_sources_node_created", "node_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    node_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("study_nodes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(50), nullable=False, default="TEXT")
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)

    node: Mapped["StudyNodeModel"] = relationship(
        "StudyNodeModel", back_populates="knowledge_sources"
    )


class QuestionModel(Base):
    """Tabela de Perguntas Abertas vinculadas diretamente a um Nó."""

    __tablename__ = "questions"
    __table_args__ = (Index("ix_questions_node_created", "node_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    node_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("study_nodes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    expected_answer: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)

    node: Mapped["StudyNodeModel"] = relationship("StudyNodeModel", back_populates="questions")
    progresses: Mapped[list["UserQuestionProgressModel"]] = relationship(
        "UserQuestionProgressModel", back_populates="question", cascade="all, delete-orphan"
    )


class UserQuestionProgressModel(Base):
    """Tabela de Progresso FSRS de Perguntas Abertas por Estudante."""

    __tablename__ = "user_question_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "question_id", name="uq_user_question_progress"),
        Index("ix_user_question_due", "user_id", "due_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="NEW")
    stability: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    difficulty: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
    last_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lapses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    user: Mapped["UserModel"] = relationship("UserModel")
    question: Mapped["QuestionModel"] = relationship("QuestionModel", back_populates="progresses")


class ReviewAuditLogModel(Base):
    """Tabela de Auditoria Histórica e Undo FSRS para Flashcards e Perguntas Abertas."""

    __tablename__ = "review_audit_logs"
    __table_args__ = (
        Index("ix_review_audit_logs_user_date", "user_id", "review_date"),
        Index("ix_review_audit_logs_user_deck", "user_id", "deck_id"),
        Index("ix_review_audit_logs_user_map", "user_id", "map_id"),
        Index(
            "ix_review_audit_logs_pagination",
            "user_id",
            "is_undone",
            "review_date",
            "logged_at",
            "id",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    item_type: Mapped[str] = mapped_column(String(20), nullable=False)
    flashcard_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("flashcards.id", ondelete="SET NULL"), nullable=True, index=True
    )
    question_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("questions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    deck_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("decks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    map_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("study_maps.id", ondelete="SET NULL"), nullable=True, index=True
    )
    node_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("study_nodes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    historical_collection_name: Mapped[str] = mapped_column(String(200), nullable=False)
    historical_topic_name: Mapped[str] = mapped_column(String(200), nullable=False)
    review_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    state_before: Mapped[str] = mapped_column(String(20), nullable=False)
    state_after: Mapped[str] = mapped_column(String(20), nullable=False)
    stability_before: Mapped[float] = mapped_column(Float, nullable=False)
    stability_after: Mapped[float] = mapped_column(Float, nullable=False)
    difficulty_before: Mapped[float] = mapped_column(Float, nullable=False)
    difficulty_after: Mapped[float] = mapped_column(Float, nullable=False)
    due_before: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reps_before: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lapses_before: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    step_before: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    level_before: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    level_after: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    evaluation_mode: Mapped[str] = mapped_column(String(50), nullable=False, default="ANKI_FSRS")
    student_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_undone: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    logged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class MediaObjectModel(Base):
    """Tabela de Objetos Binários de Mídia de Flashcards (PostgreSQL/SQLite Always Free)."""

    __tablename__ = "media_objects"

    key: Mapped[str] = mapped_column(String(512), primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
