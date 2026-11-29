"""Mappers entre modelos ORM SQLAlchemy e entidades de domínio (Camada 3 - Adaptadores)."""

from datetime import UTC, datetime
from typing import Any

from src.adapters.persistence.models import (
    DeckModel,
    FlashcardModel,
    KnowledgeSourceModel,
    QuestionModel,
    ReviewAuditLogModel,
    StudyEdgeModel,
    StudyMapModel,
    StudyNodeModel,
    UserModel,
    UserQuestionProgressModel,
)
from src.domain.entities import (
    Deck,
    Flashcard,
    KnowledgeSource,
    MediaItem,
    Question,
    ReviewAuditLog,
    StudyEdge,
    StudyMap,
    StudyNode,
    User,
    UserQuestionProgress,
)


def _ensure_utc(dt: datetime | None) -> datetime:
    """Garante que datetimes lidos do SQLite/Postgres tenham tzinfo UTC."""
    if dt is None:
        return datetime.now(UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _ensure_utc_opt(dt: datetime | None) -> datetime | None:
    return _ensure_utc(dt) if dt is not None else None


def _media_from_json(raw: list[dict[str, Any]] | None) -> tuple[MediaItem, ...]:
    if not raw:
        return ()
    return tuple(
        MediaItem(
            key=str(item["key"]),
            media_type=str(item["media_type"]),
            mime_type=str(item["mime_type"]),
            filename=str(item["filename"]),
            size_bytes=int(item["size_bytes"]),
        )
        for item in raw
    )


def _media_to_json(items: tuple[MediaItem, ...]) -> list[dict[str, Any]]:
    return [
        {
            "key": m.key,
            "media_type": m.media_type,
            "mime_type": m.mime_type,
            "filename": m.filename,
            "size_bytes": m.size_bytes,
        }
        for m in items
    ]


class UserMapper:
    """Conversor para Usuário."""

    @staticmethod
    def to_domain(model: UserModel) -> User:
        return User(
            id=model.id,
            google_sub=model.google_sub,
            email=model.email,
            name=model.name,
            avatar_url=model.avatar_url,
            created_at=model.created_at,
        )

    @staticmethod
    def to_model(entity: User) -> UserModel:
        return UserModel(
            id=entity.id,
            google_sub=entity.google_sub,
            email=entity.email,
            name=entity.name,
            avatar_url=entity.avatar_url,
            created_at=entity.created_at,
        )


class DeckMapper:
    """Conversor para Baralho e Sub-baralho."""

    @staticmethod
    def to_domain(model: DeckModel) -> Deck:
        return Deck(
            id=model.id,
            owner_id=model.owner_id,
            parent_id=model.parent_id,
            name=model.name,
            description=model.description,
            new_cards_per_day=model.new_cards_per_day,
            max_reviews_per_day=model.max_reviews_per_day,
            desired_retention=model.desired_retention,
            learning_steps=model.learning_steps,
            relearning_steps=model.relearning_steps,
            created_at=_ensure_utc(model.created_at),
            updated_at=_ensure_utc(model.updated_at),
        )

    @staticmethod
    def to_model(entity: Deck) -> DeckModel:
        return DeckModel(
            id=entity.id,
            owner_id=entity.owner_id,
            parent_id=entity.parent_id,
            name=entity.name,
            description=entity.description,
            new_cards_per_day=entity.new_cards_per_day,
            max_reviews_per_day=entity.max_reviews_per_day,
            desired_retention=entity.desired_retention,
            learning_steps=entity.learning_steps,
            relearning_steps=entity.relearning_steps,
            created_at=_ensure_utc(entity.created_at),
            updated_at=_ensure_utc(entity.updated_at),
        )


class FlashcardMapper:
    """Conversor para Flashcard FSRS com mídias."""

    @staticmethod
    def to_domain(model: FlashcardModel) -> Flashcard:
        return Flashcard(
            id=model.id,
            deck_id=model.deck_id,
            owner_id=model.owner_id,
            front_text=model.front_text,
            back_text=model.back_text,
            front_media=_media_from_json(model.front_media),
            back_media=_media_from_json(model.back_media),
            tags=tuple(model.tags or ()),
            autoplay_audio=bool(model.autoplay_audio),
            is_suspended=bool(model.is_suspended),
            state=model.state,
            stability=float(model.stability),
            difficulty=float(model.difficulty),
            due_at=_ensure_utc(model.due_at),
            last_reviewed_at=_ensure_utc_opt(model.last_reviewed_at),
            reps=int(model.reps),
            lapses=int(model.lapses),
            step_index=int(model.step_index),
            created_at=_ensure_utc(model.created_at),
            updated_at=_ensure_utc(model.updated_at),
        )

    @staticmethod
    def to_model(entity: Flashcard) -> FlashcardModel:
        return FlashcardModel(
            id=entity.id,
            deck_id=entity.deck_id,
            owner_id=entity.owner_id,
            front_text=entity.front_text,
            back_text=entity.back_text,
            front_media=_media_to_json(entity.front_media),
            back_media=_media_to_json(entity.back_media),
            tags=list(entity.tags),
            autoplay_audio=entity.autoplay_audio,
            is_suspended=entity.is_suspended,
            state=entity.state,
            stability=entity.stability,
            difficulty=entity.difficulty,
            due_at=_ensure_utc(entity.due_at),
            last_reviewed_at=_ensure_utc_opt(entity.last_reviewed_at),
            reps=entity.reps,
            lapses=entity.lapses,
            step_index=entity.step_index,
            created_at=_ensure_utc(entity.created_at),
            updated_at=_ensure_utc(entity.updated_at),
        )


class QuestionMapper:
    """Conversor para Pergunta Aberta."""

    @staticmethod
    def to_domain(model: QuestionModel) -> Question:
        return Question(
            id=model.id,
            owner_id=model.owner_id,
            node_id=model.node_id,
            prompt=str(model.prompt),
            expected_answer=str(model.expected_answer),
            created_at=model.created_at,
        )

    @staticmethod
    def to_model(entity: Question) -> QuestionModel:
        return QuestionModel(
            id=entity.id,
            owner_id=entity.owner_id,
            node_id=entity.node_id,
            prompt=entity.prompt,
            expected_answer=entity.expected_answer,
            created_at=entity.created_at,
        )


class QuestionProgressMapper:
    """Conversor para Progresso FSRS de Pergunta Aberta."""

    @staticmethod
    def to_domain(model: UserQuestionProgressModel) -> UserQuestionProgress:
        return UserQuestionProgress(
            id=model.id,
            user_id=model.user_id,
            question_id=model.question_id,
            state=model.state,
            stability=float(model.stability),
            difficulty=float(model.difficulty),
            due_at=_ensure_utc(model.due_at),
            last_reviewed_at=_ensure_utc_opt(model.last_reviewed_at),
            reps=int(model.reps),
            lapses=int(model.lapses),
            step_index=int(model.step_index),
        )

    @staticmethod
    def to_model(entity: UserQuestionProgress) -> UserQuestionProgressModel:
        return UserQuestionProgressModel(
            id=entity.id,
            user_id=entity.user_id,
            question_id=entity.question_id,
            state=entity.state,
            stability=entity.stability,
            difficulty=entity.difficulty,
            due_at=_ensure_utc(entity.due_at),
            last_reviewed_at=_ensure_utc_opt(entity.last_reviewed_at),
            reps=entity.reps,
            lapses=entity.lapses,
            step_index=entity.step_index,
        )


class ReviewAuditLogMapper:
    """Conversor para Trilha de Auditoria Histórica FSRS."""

    @staticmethod
    def to_domain(model: ReviewAuditLogModel) -> ReviewAuditLog:
        return ReviewAuditLog(
            id=model.id,
            user_id=model.user_id,
            item_type=model.item_type,
            flashcard_id=model.flashcard_id,
            question_id=model.question_id,
            deck_id=model.deck_id,
            map_id=model.map_id,
            node_id=model.node_id,
            historical_collection_name=model.historical_collection_name,
            historical_topic_name=model.historical_topic_name,
            review_date=model.review_date,
            rating=int(model.rating),
            state_before=model.state_before,
            state_after=model.state_after,
            stability_before=float(model.stability_before),
            stability_after=float(model.stability_after),
            difficulty_before=float(model.difficulty_before),
            difficulty_after=float(model.difficulty_after),
            due_before=_ensure_utc(model.due_before),
            due_after=_ensure_utc(model.due_after),
            reps_before=int(model.reps_before),
            lapses_before=int(model.lapses_before),
            step_before=int(model.step_before),
            level_before=int(model.level_before),
            level_after=int(model.level_after),
            evaluation_mode=model.evaluation_mode,
            student_answer=model.student_answer,
            is_undone=bool(model.is_undone),
            logged_at=_ensure_utc_opt(model.logged_at),
        )

    @staticmethod
    def to_model(entity: ReviewAuditLog) -> ReviewAuditLogModel:
        return ReviewAuditLogModel(
            id=entity.id,
            user_id=entity.user_id,
            item_type=entity.item_type,
            flashcard_id=entity.flashcard_id,
            question_id=entity.question_id,
            deck_id=entity.deck_id,
            map_id=entity.map_id,
            node_id=entity.node_id,
            historical_collection_name=entity.historical_collection_name,
            historical_topic_name=entity.historical_topic_name,
            review_date=entity.review_date,
            rating=entity.rating,
            state_before=entity.state_before,
            state_after=entity.state_after,
            stability_before=entity.stability_before,
            stability_after=entity.stability_after,
            difficulty_before=entity.difficulty_before,
            difficulty_after=entity.difficulty_after,
            due_before=_ensure_utc(entity.due_before),
            due_after=_ensure_utc(entity.due_after),
            reps_before=entity.reps_before,
            lapses_before=entity.lapses_before,
            step_before=entity.step_before,
            level_before=entity.level_before,
            level_after=entity.level_after,
            evaluation_mode=entity.evaluation_mode,
            student_answer=entity.student_answer,
            is_undone=entity.is_undone,
            logged_at=_ensure_utc(entity.logged_at) if entity.logged_at else datetime.now(UTC),
        )


class KnowledgeSourceMapper:
    """Conversor para Fonte de Conhecimento vinculada ao Nó."""

    @staticmethod
    def to_domain(model: KnowledgeSourceModel) -> KnowledgeSource:
        return KnowledgeSource(
            id=model.id,
            owner_id=model.owner_id,
            node_id=model.node_id,
            title=model.title,
            content_type=model.content_type,
            char_count=int(model.char_count),
            raw_text=model.raw_text or "",
            created_at=model.created_at,
        )

    @staticmethod
    def to_model(entity: KnowledgeSource) -> KnowledgeSourceModel:
        return KnowledgeSourceModel(
            id=entity.id,
            owner_id=entity.owner_id,
            node_id=entity.node_id,
            title=entity.title,
            content_type=entity.content_type,
            char_count=entity.char_count,
            raw_text=entity.raw_text,
            created_at=entity.created_at,
        )


class StudyMapMapper:
    """Conversor para Mapa de Estudos RPG."""

    @staticmethod
    def to_domain(model: StudyMapModel) -> StudyMap:
        return StudyMap(
            id=model.id,
            owner_id=model.owner_id,
            title=model.title,
            description=model.description,
            is_public=model.is_public,
            parent_node_id=model.parent_node_id,
            created_at=_ensure_utc(model.created_at),
            updated_at=_ensure_utc(model.updated_at),
        )

    @staticmethod
    def to_model(entity: StudyMap) -> StudyMapModel:
        return StudyMapModel(
            id=entity.id,
            owner_id=entity.owner_id,
            title=entity.title,
            description=entity.description,
            is_public=entity.is_public,
            parent_node_id=entity.parent_node_id,
            created_at=_ensure_utc(entity.created_at),
            updated_at=_ensure_utc(entity.updated_at),
        )


class StudyNodeMapper:
    """Conversor para Nó da Árvore de Conhecimento."""

    @staticmethod
    def to_domain(model: StudyNodeModel) -> StudyNode:
        return StudyNode(
            id=model.id,
            map_id=model.map_id,
            title=model.title,
            description=model.description,
            theory_content=model.theory_content or "",
            pos_x=float(model.pos_x),
            pos_y=float(model.pos_y),
            icon=model.icon,
            created_at=_ensure_utc(model.created_at),
            updated_at=_ensure_utc(model.updated_at),
        )

    @staticmethod
    def to_model(entity: StudyNode) -> StudyNodeModel:
        return StudyNodeModel(
            id=entity.id,
            map_id=entity.map_id,
            title=entity.title,
            description=entity.description,
            theory_content=entity.theory_content,
            pos_x=entity.pos_x,
            pos_y=entity.pos_y,
            icon=entity.icon,
            created_at=_ensure_utc(entity.created_at),
            updated_at=_ensure_utc(entity.updated_at),
        )


class StudyEdgeMapper:
    """Conversor para Aresta de Pré-requisito."""

    @staticmethod
    def to_domain(model: StudyEdgeModel) -> StudyEdge:
        return StudyEdge(
            id=model.id,
            map_id=model.map_id,
            source_node_id=model.source_node_id,
            target_node_id=model.target_node_id,
            required_level=int(model.required_level) if model.required_level is not None else 1,
            created_at=_ensure_utc(model.created_at),
        )

    @staticmethod
    def to_model(entity: StudyEdge) -> StudyEdgeModel:
        return StudyEdgeModel(
            id=entity.id,
            map_id=entity.map_id,
            source_node_id=entity.source_node_id,
            target_node_id=entity.target_node_id,
            required_level=entity.required_level,
            created_at=_ensure_utc(entity.created_at),
        )
