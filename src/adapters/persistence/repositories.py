"""Implementações concretas dos repositórios utilizando SQLAlchemy 2.0 (Camada 3 - Adaptadores)."""

from collections.abc import Iterator
from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from src.adapters.persistence.mappers import (
    DeckMapper,
    FlashcardMapper,
    KnowledgeSourceMapper,
    QuestionMapper,
    QuestionProgressMapper,
    ReviewAuditLogMapper,
    StudyEdgeMapper,
    StudyMapMapper,
    StudyNodeMapper,
    UserMapper,
    _ensure_utc,
    _ensure_utc_opt,
)
from src.adapters.persistence.models import (
    DeckModel,
    FlashcardModel,
    KnowledgeSourceModel,
    MediaObjectModel,
    QuestionModel,
    ReviewAuditLogModel,
    StudyEdgeModel,
    StudyMapModel,
    StudyNodeModel,
    UserModel,
    UserQuestionProgressModel,
)
from src.application.dto.question_dto import DueQuestionItemDTO
from src.application.ports.repositories import (
    IDeckRepository,
    IFlashcardRepository,
    IKnowledgeSourceRepository,
    IQuestionProgressRepository,
    IQuestionRepository,
    IReviewAuditRepository,
    IStudyEdgeRepository,
    IStudyMapRepository,
    IStudyNodeRepository,
    IUnitOfWork,
    IUserRepository,
)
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
from src.domain.fsrs import FSRSSchedulerService, FSRSState


class SqlAlchemyUserRepository(IUserRepository):
    """Repositório SQLAlchemy para Usuários."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, user: User) -> None:
        model = UserMapper.to_model(user)
        self._session.merge(model)
        self._session.commit()

    def get_by_id(self, user_id: UUID) -> User | None:
        stmt = select(UserModel).where(UserModel.id == user_id)
        model = self._session.scalars(stmt).first()
        return UserMapper.to_domain(model) if model else None

    def get_by_google_sub(self, google_sub: str) -> User | None:
        stmt = select(UserModel).where(UserModel.google_sub == google_sub.strip())
        model = self._session.scalars(stmt).first()
        return UserMapper.to_domain(model) if model else None

    def get_by_email(self, email: str) -> User | None:
        stmt = select(UserModel).where(
            func.lower(func.trim(UserModel.email)) == email.strip().lower()
        )
        model = self._session.scalars(stmt).first()
        return UserMapper.to_domain(model) if model else None

    def delete(self, user_id: UUID) -> None:
        stmt = select(UserModel).where(UserModel.id == user_id)
        user = self._session.scalars(stmt).first()
        if user:
            self._session.execute(
                delete(MediaObjectModel).where(MediaObjectModel.owner_id == user_id)
            )
            self._session.delete(user)
            self._session.flush()


class SqlAlchemyDeckRepository(IDeckRepository):
    """Repositório SQLAlchemy para Baralhos e Sub-baralhos estilo Anki."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, deck: Deck) -> Deck:
        existing = self._session.get(DeckModel, deck.id)
        if existing:
            existing.parent_id = deck.parent_id
            existing.name = deck.name
            existing.description = deck.description
            existing.new_cards_per_day = deck.new_cards_per_day
            existing.max_reviews_per_day = deck.max_reviews_per_day
            existing.desired_retention = deck.desired_retention
            existing.learning_steps = deck.learning_steps
            existing.relearning_steps = deck.relearning_steps
            existing.updated_at = deck.updated_at
            model = existing
        else:
            model = DeckMapper.to_model(deck)
            self._session.add(model)
        self._session.flush()
        return DeckMapper.to_domain(model)

    def get_by_id(self, deck_id: UUID) -> Deck | None:
        model = self._session.get(DeckModel, deck_id)
        return DeckMapper.to_domain(model) if model else None

    def list_by_owner(self, owner_id: UUID) -> list[Deck]:
        stmt = (
            select(DeckModel)
            .where(DeckModel.owner_id == owner_id)
            .order_by(func.lower(DeckModel.name).asc(), DeckModel.created_at.asc())
        )
        return [DeckMapper.to_domain(m) for m in self._session.scalars(stmt).all()]

    def get_descendant_ids(self, owner_id: UUID, deck_id: UUID) -> list[UUID]:
        stmt = select(DeckModel.id, DeckModel.parent_id).where(DeckModel.owner_id == owner_id)
        rows = self._session.execute(stmt).all()
        children_map: dict[UUID | None, list[UUID]] = {}
        known_ids: set[UUID] = set()
        for d_id, p_id in rows:
            known_ids.add(d_id)
            children_map.setdefault(p_id, []).append(d_id)

        if deck_id not in known_ids:
            return []

        result: list[UUID] = []
        queue = [deck_id]
        visited: set[UUID] = set()
        while queue:
            curr = queue.pop(0)
            if curr in visited:  # pragma: no cover
                continue
            visited.add(curr)
            result.append(curr)
            queue.extend(children_map.get(curr, []))
        return result

    def exists_sibling_by_name(
        self,
        owner_id: UUID,
        parent_id: UUID | None,
        name: str,
        exclude_id: UUID | None = None,
    ) -> bool:
        stmt = select(DeckModel.id).where(
            DeckModel.owner_id == owner_id,
            func.lower(func.trim(DeckModel.name)) == name.strip().lower(),
        )
        if parent_id is None:
            stmt = stmt.where(DeckModel.parent_id.is_(None))
        else:
            stmt = stmt.where(DeckModel.parent_id == parent_id)
        if exclude_id is not None:
            stmt = stmt.where(DeckModel.id != exclude_id)
        return self._session.scalars(stmt).first() is not None

    def delete(self, deck_id: UUID) -> None:
        model = self._session.get(DeckModel, deck_id)
        if model:
            self._session.delete(model)
            self._session.flush()


class SqlAlchemyFlashcardRepository(IFlashcardRepository):
    """Repositório SQLAlchemy para Flashcards com agendamento FSRS."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, flashcard: Flashcard) -> Flashcard:
        model = FlashcardMapper.to_model(flashcard)
        merged = self._session.merge(model)
        self._session.flush()
        return FlashcardMapper.to_domain(merged)

    def save_all(self, flashcards: list[Flashcard]) -> list[Flashcard]:
        saved: list[Flashcard] = []
        for fc in flashcards:
            merged = self._session.merge(FlashcardMapper.to_model(fc))
            saved.append(FlashcardMapper.to_domain(merged))
        self._session.flush()
        return saved

    def get_by_id(self, flashcard_id: UUID) -> Flashcard | None:
        model = self._session.get(FlashcardModel, flashcard_id)
        return FlashcardMapper.to_domain(model) if model else None

    def delete(self, flashcard_id: UUID) -> None:
        model = self._session.get(FlashcardModel, flashcard_id)
        if model:
            self._session.delete(model)
            self._session.flush()

    def list_by_owner(self, owner_id: UUID) -> list[Flashcard]:
        stmt = (
            select(FlashcardModel)
            .where(FlashcardModel.owner_id == owner_id)
            .order_by(FlashcardModel.created_at.asc(), FlashcardModel.id.asc())
        )
        return [FlashcardMapper.to_domain(m) for m in self._session.scalars(stmt).all()]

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
        if not deck_ids:
            return []

        stmt = select(FlashcardModel).where(
            FlashcardModel.owner_id == owner_id,
            FlashcardModel.deck_id.in_(deck_ids),
        )
        if state is not None and state.strip():
            stmt = stmt.where(FlashcardModel.state == state.strip().upper())
        if suspended is not None:
            stmt = stmt.where(FlashcardModel.is_suspended.is_(suspended))
        if query is not None and query.strip():
            needle = query.strip().lower()
            stmt = stmt.where(
                or_(
                    func.lower(FlashcardModel.front_text).contains(needle, autoescape=True),
                    func.lower(FlashcardModel.back_text).contains(needle, autoescape=True),
                )
            )

        stmt = stmt.order_by(FlashcardModel.created_at.desc(), FlashcardModel.id.desc())
        if tag and tag.strip():
            target_tag = tag.strip().lower()
            models = self._session.scalars(stmt).all()
            filtered = [
                FlashcardMapper.to_domain(m)
                for m in models
                if any(str(t).lower() == target_tag for t in (m.tags or []))
            ]
            return filtered[offset : offset + limit]

        models = self._session.scalars(stmt.limit(limit).offset(offset)).all()
        return [FlashcardMapper.to_domain(m) for m in models]

    def count_stats_by_deck(self, owner_id: UUID, now: datetime) -> dict[UUID, dict[str, int]]:
        now_utc = _ensure_utc(now)
        stmt = select(
            FlashcardModel.deck_id,
            FlashcardModel.state,
            FlashcardModel.due_at,
            FlashcardModel.is_suspended,
        ).where(FlashcardModel.owner_id == owner_id)
        rows = self._session.execute(stmt).all()

        stats: dict[UUID, dict[str, int]] = {}
        for d_id, state, due_at, is_suspended in rows:
            bucket = stats.setdefault(
                d_id,
                {"new": 0, "learning": 0, "review": 0, "total": 0, "suspended": 0},
            )
            bucket["total"] += 1
            if is_suspended:
                bucket["suspended"] += 1
                continue
            if state == "NEW":
                bucket["new"] += 1
            elif state in ("LEARNING", "RELEARNING"):
                bucket["learning"] += 1
            elif state == "REVIEW" and _ensure_utc(due_at) <= now_utc:
                bucket["review"] += 1
        return stats

    def get_study_candidates(
        self, owner_id: UUID, deck_ids: list[UUID], learn_ahead_cutoff: datetime
    ) -> list[Flashcard]:
        if not deck_ids:
            return []
        cutoff_utc = _ensure_utc(learn_ahead_cutoff)
        stmt = (
            select(FlashcardModel)
            .where(
                FlashcardModel.owner_id == owner_id,
                FlashcardModel.deck_id.in_(deck_ids),
                FlashcardModel.is_suspended.is_(False),
                or_(
                    FlashcardModel.state == "NEW",
                    FlashcardModel.due_at <= cutoff_utc,
                ),
            )
            .order_by(FlashcardModel.due_at.asc(), FlashcardModel.created_at.asc())
        )
        return [FlashcardMapper.to_domain(m) for m in self._session.scalars(stmt).all()]


class SqlAlchemyQuestionRepository(IQuestionRepository):
    """Repositório SQLAlchemy para Perguntas Abertas vinculadas a Nós."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, question: Question) -> None:
        model = QuestionMapper.to_model(question)
        self._session.merge(model)
        self._session.flush()

    def get_by_id(self, question_id: UUID) -> Question | None:
        model = self._session.get(QuestionModel, question_id)
        return QuestionMapper.to_domain(model) if model else None

    def list_by_node(self, node_id: UUID) -> list[Question]:
        stmt = (
            select(QuestionModel)
            .where(QuestionModel.node_id == node_id)
            .order_by(QuestionModel.created_at.asc(), QuestionModel.id.asc())
        )
        return [QuestionMapper.to_domain(m) for m in self._session.scalars(stmt).all()]

    def list_by_owner(self, owner_id: UUID) -> list[Question]:
        stmt = (
            select(QuestionModel)
            .where(QuestionModel.owner_id == owner_id)
            .order_by(QuestionModel.created_at.asc(), QuestionModel.id.asc())
        )
        return [QuestionMapper.to_domain(m) for m in self._session.scalars(stmt).all()]

    def delete(self, question_id: UUID) -> None:
        model = self._session.get(QuestionModel, question_id)
        if model:
            self._session.delete(model)
            self._session.flush()


class SqlAlchemyQuestionProgressRepository(IQuestionProgressRepository):
    """Repositório SQLAlchemy para Progresso FSRS de Perguntas Abertas."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, progress: UserQuestionProgress) -> None:
        model = QuestionProgressMapper.to_model(progress)
        self._session.merge(model)
        self._session.flush()

    def get_by_user_and_question(
        self, user_id: UUID, question_id: UUID
    ) -> UserQuestionProgress | None:
        stmt = select(UserQuestionProgressModel).where(
            UserQuestionProgressModel.user_id == user_id,
            UserQuestionProgressModel.question_id == question_id,
        )
        model = self._session.scalars(stmt).first()
        return QuestionProgressMapper.to_domain(model) if model else None

    def get_due_questions(
        self,
        user_id: UUID,
        now: datetime,
        learn_ahead_cutoff: datetime,
        map_id: UUID | None = None,
        node_id: UUID | None = None,
        limit: int = 50,
    ) -> list[DueQuestionItemDTO]:
        now_utc = _ensure_utc(now)
        cutoff_utc = _ensure_utc(learn_ahead_cutoff)
        stmt = (
            select(
                QuestionModel.id.label("question_id"),
                StudyMapModel.id.label("map_id"),
                StudyNodeModel.id.label("node_id"),
                StudyMapModel.title.label("map_title"),
                StudyNodeModel.title.label("node_title"),
                QuestionModel.prompt,
                QuestionModel.expected_answer,
                UserQuestionProgressModel.state,
                UserQuestionProgressModel.stability,
                UserQuestionProgressModel.difficulty,
                UserQuestionProgressModel.due_at,
                UserQuestionProgressModel.last_reviewed_at,
                UserQuestionProgressModel.reps,
                UserQuestionProgressModel.lapses,
                UserQuestionProgressModel.step_index,
                (StudyMapModel.owner_id == user_id).label("can_edit"),
            )
            .join(QuestionModel, UserQuestionProgressModel.question_id == QuestionModel.id)
            .join(StudyNodeModel, QuestionModel.node_id == StudyNodeModel.id)
            .join(StudyMapModel, StudyNodeModel.map_id == StudyMapModel.id)
            .where(
                UserQuestionProgressModel.user_id == user_id,
                or_(
                    UserQuestionProgressModel.state == "NEW",
                    UserQuestionProgressModel.due_at <= cutoff_utc,
                ),
            )
        )
        if map_id is not None:
            stmt = stmt.where(StudyMapModel.id == map_id)
        if node_id is not None:
            stmt = stmt.where(StudyNodeModel.id == node_id)

        rows = self._session.execute(stmt).all()
        items_with_priority: list[tuple[int, datetime, DueQuestionItemDTO]] = []
        for row in rows:
            due_utc = _ensure_utc(row.due_at)
            fsrs_state = FSRSState(
                state=row.state,
                stability=float(row.stability),
                difficulty=float(row.difficulty),
                due_at=due_utc,
                last_reviewed_at=_ensure_utc_opt(row.last_reviewed_at),
                reps=int(row.reps),
                lapses=int(row.lapses),
                step_index=int(row.step_index),
            )
            if row.state in ("LEARNING", "RELEARNING") and due_utc <= now_utc:
                prio = 0
            elif row.state == "REVIEW" and due_utc <= now_utc:
                prio = 1
            elif row.state == "NEW":
                prio = 2
            elif row.state in ("LEARNING", "RELEARNING"):
                prio = 3
            else:  # pragma: no cover
                continue

            dto = DueQuestionItemDTO(
                question_id=row.question_id,
                map_id=row.map_id,
                node_id=row.node_id,
                map_title=row.map_title,
                node_title=row.node_title,
                prompt=row.prompt,
                expected_answer=row.expected_answer,
                state=row.state,
                stability=float(row.stability),
                difficulty=float(row.difficulty),
                current_level=FSRSSchedulerService.derive_mastery_level(
                    row.state, float(row.stability)
                ),
                due_at=due_utc,
                preview_intervals=FSRSSchedulerService.preview_intervals(fsrs_state, now_utc),
                can_edit=bool(row.can_edit),
            )
            items_with_priority.append((prio, due_utc, dto))

        items_with_priority.sort(key=lambda item: (item[0], item[1], item[2].question_id))
        return [item[2] for item in items_with_priority[:limit]]

    def count_due_questions(
        self, user_id: UUID, now: datetime, learn_ahead_cutoff: datetime | None = None
    ) -> int:
        cutoff = _ensure_utc(learn_ahead_cutoff if learn_ahead_cutoff is not None else now)
        stmt = select(func.count(UserQuestionProgressModel.id)).where(
            UserQuestionProgressModel.user_id == user_id,
            or_(
                UserQuestionProgressModel.state == "NEW",
                UserQuestionProgressModel.due_at <= cutoff,
            ),
        )
        count = self._session.scalar(stmt)
        return int(count) if count is not None else 0

    def get_next_review_date(self, user_id: UUID, now: datetime) -> datetime | None:
        now_utc = _ensure_utc(now)
        stmt = select(func.min(UserQuestionProgressModel.due_at)).where(
            UserQuestionProgressModel.user_id == user_id,
            UserQuestionProgressModel.state != "NEW",
            UserQuestionProgressModel.due_at > now_utc,
        )
        nxt = self._session.scalar(stmt)
        return _ensure_utc_opt(nxt)

    def initialize_progress_for_questions(
        self, user_id: UUID, question_ids: list[UUID], initial_due: datetime
    ) -> None:
        if not question_ids:
            return

        bind = self._session.get_bind()
        dialect_name = bind.dialect.name if bind else "sqlite"
        due_utc = _ensure_utc(initial_due)

        records = [
            {
                "id": uuid4(),
                "user_id": user_id,
                "question_id": q_id,
                "state": "NEW",
                "stability": 0.0,
                "difficulty": 0.0,
                "due_at": due_utc,
                "last_reviewed_at": None,
                "reps": 0,
                "lapses": 0,
                "step_index": 0,
            }
            for q_id in question_ids
        ]

        insert_stmt: Any
        if dialect_name == "postgresql":  # pragma: no cover
            from sqlalchemy.dialects.postgresql import insert as pg_insert

            insert_stmt = (
                pg_insert(UserQuestionProgressModel)
                .values(records)
                .on_conflict_do_nothing(index_elements=["user_id", "question_id"])
            )
        else:
            from sqlalchemy.dialects.sqlite import insert as sqlite_insert

            insert_stmt = (
                sqlite_insert(UserQuestionProgressModel)
                .values(records)
                .on_conflict_do_nothing(index_elements=["user_id", "question_id"])
            )

        self._session.execute(insert_stmt)
        self._session.flush()

    def list_by_user(self, user_id: UUID) -> list[UserQuestionProgress]:
        stmt = (
            select(UserQuestionProgressModel)
            .where(UserQuestionProgressModel.user_id == user_id)
            .order_by(UserQuestionProgressModel.id)
        )
        models = self._session.scalars(stmt).all()
        return [QuestionProgressMapper.to_domain(m) for m in models]

    def get_by_questions(
        self, user_id: UUID, question_ids: list[UUID]
    ) -> dict[UUID, UserQuestionProgress]:
        if not question_ids:
            return {}
        stmt = select(UserQuestionProgressModel).where(
            UserQuestionProgressModel.user_id == user_id,
            UserQuestionProgressModel.question_id.in_(question_ids),
        )
        models = self._session.scalars(stmt).all()
        return {m.question_id: QuestionProgressMapper.to_domain(m) for m in models}


class SqlAlchemyReviewAuditRepository(IReviewAuditRepository):
    """Repositório SQLAlchemy para Auditoria Histórica e Undo FSRS."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, log: ReviewAuditLog) -> None:
        model = ReviewAuditLogMapper.to_model(log)
        self._session.add(model)
        self._session.flush()

    def list_by_user(
        self,
        user_id: UUID,
        limit: int = 50,
        offset: int = 0,
        item_type: str | None = None,
        deck_id: UUID | None = None,
        map_id: UUID | None = None,
    ) -> list[ReviewAuditLog]:
        stmt = select(ReviewAuditLogModel).where(
            ReviewAuditLogModel.user_id == user_id,
            ReviewAuditLogModel.is_undone.is_(False),
        )
        if item_type is not None:
            stmt = stmt.where(ReviewAuditLogModel.item_type == item_type)
        if deck_id is not None:
            stmt = stmt.where(ReviewAuditLogModel.deck_id == deck_id)
        if map_id is not None:
            stmt = stmt.where(ReviewAuditLogModel.map_id == map_id)

        stmt = (
            stmt.order_by(
                ReviewAuditLogModel.review_date.desc(),
                ReviewAuditLogModel.logged_at.desc(),
                ReviewAuditLogModel.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
        models = self._session.scalars(stmt).all()
        return [ReviewAuditLogMapper.to_domain(m) for m in models]

    def count_by_user(
        self,
        user_id: UUID,
        item_type: str | None = None,
        deck_id: UUID | None = None,
        map_id: UUID | None = None,
    ) -> int:
        stmt = select(func.count(ReviewAuditLogModel.id)).where(
            ReviewAuditLogModel.user_id == user_id,
            ReviewAuditLogModel.is_undone.is_(False),
        )
        if item_type is not None:
            stmt = stmt.where(ReviewAuditLogModel.item_type == item_type)
        if deck_id is not None:
            stmt = stmt.where(ReviewAuditLogModel.deck_id == deck_id)
        if map_id is not None:
            stmt = stmt.where(ReviewAuditLogModel.map_id == map_id)
        count = self._session.scalar(stmt)
        return int(count) if count is not None else 0

    def get_all_by_user(self, user_id: UUID) -> list[ReviewAuditLog]:
        stmt = (
            select(ReviewAuditLogModel)
            .where(
                ReviewAuditLogModel.user_id == user_id,
                ReviewAuditLogModel.is_undone.is_(False),
            )
            .order_by(
                ReviewAuditLogModel.review_date.asc(),
                ReviewAuditLogModel.logged_at.asc(),
                ReviewAuditLogModel.id.asc(),
            )
        )
        return [ReviewAuditLogMapper.to_domain(m) for m in self._session.scalars(stmt).all()]

    def stream_by_user(self, user_id: UUID, chunk_size: int = 1000) -> Iterator[ReviewAuditLog]:
        stmt = (
            select(ReviewAuditLogModel)
            .where(
                ReviewAuditLogModel.user_id == user_id,
                ReviewAuditLogModel.is_undone.is_(False),
            )
            .order_by(
                ReviewAuditLogModel.review_date.asc(),
                ReviewAuditLogModel.logged_at.asc(),
                ReviewAuditLogModel.id.asc(),
            )
            .execution_options(yield_per=chunk_size)
        )
        for model in self._session.scalars(stmt):
            yield ReviewAuditLogMapper.to_domain(model)

    def get_active_dates_count(self, user_id: UUID) -> int:
        stmt = select(func.count(func.distinct(ReviewAuditLogModel.review_date))).where(
            ReviewAuditLogModel.user_id == user_id,
            ReviewAuditLogModel.is_undone.is_(False),
        )
        count = self._session.scalar(stmt)
        return int(count) if count is not None else 0

    def count_today_flashcard_reviews_by_deck(
        self, user_id: UUID, review_date: date
    ) -> dict[UUID, tuple[int, int]]:
        stmt = (
            select(
                ReviewAuditLogModel.deck_id,
                ReviewAuditLogModel.state_before,
                func.count(ReviewAuditLogModel.id),
            )
            .where(
                ReviewAuditLogModel.user_id == user_id,
                ReviewAuditLogModel.item_type == "FLASHCARD",
                ReviewAuditLogModel.review_date == review_date,
                ReviewAuditLogModel.is_undone.is_(False),
                ReviewAuditLogModel.deck_id.is_not(None),
            )
            .group_by(ReviewAuditLogModel.deck_id, ReviewAuditLogModel.state_before)
        )
        counts: dict[UUID, list[int]] = {}
        for d_id, state_before, cnt in self._session.execute(stmt).all():
            if d_id is None:  # pragma: no cover
                continue
            pair = counts.setdefault(d_id, [0, 0])
            if state_before == "NEW":
                pair[0] += int(cnt)
            elif state_before == "REVIEW":
                pair[1] += int(cnt)
        return {d_id: (pair[0], pair[1]) for d_id, pair in counts.items()}

    def get_last_undoable_flashcard_review(
        self, user_id: UUID, deck_ids: list[UUID] | None = None
    ) -> ReviewAuditLog | None:
        stmt = select(ReviewAuditLogModel).where(
            ReviewAuditLogModel.user_id == user_id,
            ReviewAuditLogModel.item_type == "FLASHCARD",
            ReviewAuditLogModel.is_undone.is_(False),
            ReviewAuditLogModel.flashcard_id.is_not(None),
        )
        if deck_ids:
            stmt = stmt.where(ReviewAuditLogModel.deck_id.in_(deck_ids))
        stmt = stmt.order_by(
            ReviewAuditLogModel.logged_at.desc(),
            ReviewAuditLogModel.id.desc(),
        ).limit(1)
        model = self._session.scalars(stmt).first()
        return ReviewAuditLogMapper.to_domain(model) if model else None

    def mark_undone(self, log_id: UUID) -> None:
        stmt = (
            update(ReviewAuditLogModel)
            .where(ReviewAuditLogModel.id == log_id)
            .values(is_undone=True)
        )
        self._session.execute(stmt)
        self._session.flush()


class SqlAlchemyUnitOfWork(IUnitOfWork):
    """Implementação concreta de IUnitOfWork usando Session do SQLAlchemy."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def commit(self) -> None:
        self._session.commit()

    def rollback(self) -> None:
        self._session.rollback()


class SqlAlchemyKnowledgeSourceRepository(IKnowledgeSourceRepository):
    """Repositório SQLAlchemy para Fontes de Conhecimento vinculadas a Nós."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, source: KnowledgeSource) -> KnowledgeSource:
        existing = self._session.get(KnowledgeSourceModel, source.id)
        if existing:
            existing.title = source.title
            existing.content_type = source.content_type
            existing.char_count = source.char_count
            existing.raw_text = source.raw_text
            existing.node_id = source.node_id
            model = existing
        else:
            model = KnowledgeSourceMapper.to_model(source)
            self._session.add(model)
        self._session.flush()
        return KnowledgeSourceMapper.to_domain(model)

    def get_by_id(self, source_id: UUID) -> KnowledgeSource | None:
        model = self._session.get(KnowledgeSourceModel, source_id)
        return KnowledgeSourceMapper.to_domain(model) if model else None

    def list_by_node(self, node_id: UUID) -> list[KnowledgeSource]:
        stmt = (
            select(KnowledgeSourceModel)
            .where(KnowledgeSourceModel.node_id == node_id)
            .order_by(KnowledgeSourceModel.created_at.desc(), KnowledgeSourceModel.id.desc())
        )
        return [KnowledgeSourceMapper.to_domain(m) for m in self._session.scalars(stmt).all()]

    def delete(self, source_id: UUID) -> bool:
        model = self._session.get(KnowledgeSourceModel, source_id)
        if not model:
            return False
        self._session.delete(model)
        self._session.flush()
        return True


# --- Árvore de Estudos RPG & Grafo de Conhecimento ---


class SqlAlchemyStudyMapRepository(IStudyMapRepository):
    """Repositório SQLAlchemy para Mapas de Estudo RPG."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, map_id: UUID) -> StudyMap | None:
        stmt = (
            select(StudyMapModel)
            .options(selectinload(StudyMapModel.nodes), selectinload(StudyMapModel.edges))
            .where(StudyMapModel.id == map_id)
        )
        model = self._session.scalars(stmt).first()
        return StudyMapMapper.to_domain(model) if model else None

    def list_by_owner(self, owner_id: UUID) -> list[StudyMap]:
        stmt = (
            select(StudyMapModel)
            .where(StudyMapModel.owner_id == owner_id)
            .order_by(StudyMapModel.created_at.desc())
        )
        return [StudyMapMapper.to_domain(m) for m in self._session.scalars(stmt).all()]

    def save(self, study_map: StudyMap) -> StudyMap:
        model = self._session.get(StudyMapModel, study_map.id)
        if model:
            model.title = study_map.title
            model.description = study_map.description
            model.is_public = study_map.is_public
            model.parent_node_id = study_map.parent_node_id
            model.updated_at = study_map.updated_at
        else:
            model = StudyMapMapper.to_model(study_map)
            self._session.add(model)
        self._session.commit()
        return StudyMapMapper.to_domain(model)

    def delete(self, map_id: UUID) -> None:
        model = self._session.get(StudyMapModel, map_id)
        if model:
            self._session.delete(model)
            self._session.commit()


class SqlAlchemyStudyNodeRepository(IStudyNodeRepository):
    """Repositório SQLAlchemy para Nós da Árvore de Estudos."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, node_id: UUID) -> StudyNode | None:
        model = self._session.get(StudyNodeModel, node_id)
        return StudyNodeMapper.to_domain(model) if model else None

    def list_by_map(self, map_id: UUID) -> list[StudyNode]:
        stmt = (
            select(StudyNodeModel)
            .where(StudyNodeModel.map_id == map_id)
            .order_by(StudyNodeModel.created_at.asc())
        )
        return [StudyNodeMapper.to_domain(m) for m in self._session.scalars(stmt).all()]

    def save(self, node: StudyNode) -> StudyNode:
        model = self._session.get(StudyNodeModel, node.id)
        if model:
            model.title = node.title
            model.description = node.description
            model.theory_content = node.theory_content
            model.pos_x = node.pos_x
            model.pos_y = node.pos_y
            model.icon = node.icon
            model.updated_at = node.updated_at
        else:
            model = StudyNodeMapper.to_model(node)
            self._session.add(model)
        self._session.commit()
        return StudyNodeMapper.to_domain(model)

    def update_positions_batch(self, positions: list[tuple[UUID, float, float]]) -> None:
        for node_id, x, y in positions:
            model = self._session.get(StudyNodeModel, node_id)
            if model:
                model.pos_x = float(x)
                model.pos_y = float(y)
        self._session.commit()

    def delete(self, node_id: UUID) -> None:
        model = self._session.get(StudyNodeModel, node_id)
        if model:
            self._session.delete(model)
            self._session.commit()


class SqlAlchemyStudyEdgeRepository(IStudyEdgeRepository):
    """Repositório SQLAlchemy para Arestas de Pré-requisito."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_by_map(self, map_id: UUID) -> list[StudyEdge]:
        stmt = select(StudyEdgeModel).where(StudyEdgeModel.map_id == map_id)
        return [StudyEdgeMapper.to_domain(m) for m in self._session.scalars(stmt).all()]

    def get_by_id(self, edge_id: UUID) -> StudyEdge | None:
        model = self._session.get(StudyEdgeModel, edge_id)
        return StudyEdgeMapper.to_domain(model) if model else None

    def save(self, edge: StudyEdge) -> StudyEdge:
        existing = self._session.get(StudyEdgeModel, edge.id)
        if existing:
            existing.required_level = edge.required_level
            self._session.commit()
            return StudyEdgeMapper.to_domain(existing)
        model = StudyEdgeMapper.to_model(edge)
        self._session.add(model)
        self._session.commit()
        return StudyEdgeMapper.to_domain(model)

    def update(self, edge: StudyEdge) -> StudyEdge:
        return self.save(edge)

    def update_edge(self, edge: StudyEdge) -> StudyEdge:
        return self.save(edge)

    def delete(self, edge_id: UUID) -> None:
        model = self._session.get(StudyEdgeModel, edge_id)
        if model:
            self._session.delete(model)
            self._session.commit()
