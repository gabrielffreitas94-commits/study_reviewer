"""Repositórios e adaptadores Fake em memória para testes unitários da Camada Application."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID

from src.application.dto.auth_dto import GoogleUserInfoDTO, SessionPayloadDTO
from src.application.dto.question_dto import DueQuestionItemDTO
from src.application.ports.media_storage import (
    build_local_media_get_url,
    validate_media_key_format,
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
from src.domain.exceptions import EntityNotFoundError
from src.domain.fsrs import FSRSSchedulerService


class FakeClockService:
    """Relógio determinístico controlável em testes."""

    def __init__(self, current: datetime | None = None) -> None:
        self._now = current or datetime(2026, 11, 29, 12, 0, tzinfo=UTC)

    def set_now(self, dt: datetime) -> None:
        self._now = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)

    def today(self) -> date:
        return self._now.date()

    def now(self) -> datetime:
        return self._now


class FakeMediaStorage:
    """Armazenamento em memória implementando IMediaStorage."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    @property
    def backend_name(self) -> str:
        return "local"

    async def put_bytes(self, key: str, data: bytes, mime_type: str) -> str:
        clean = validate_media_key_format(key)
        self.objects[clean] = (data, mime_type)
        return clean

    async def get_bytes(self, key: str) -> bytes:
        clean = validate_media_key_format(key)
        if clean not in self.objects:
            raise EntityNotFoundError("Mídia não encontrada.")
        return self.objects[clean][0]

    async def delete_object(self, key: str) -> None:
        clean = validate_media_key_format(key)
        self.objects.pop(clean, None)

    async def create_presigned_put_url(
        self, key: str, mime_type: str, expires_in: int = 300
    ) -> str:
        _ = (mime_type, expires_in)
        return f"/api/v1/media/upload?key={validate_media_key_format(key)}"

    async def create_presigned_get_url(self, key: str, expires_in: int = 3600) -> str:
        _ = expires_in
        return build_local_media_get_url(validate_media_key_format(key))


class FakeUserRepository:
    """Repositório em memória de usuários."""

    def __init__(self) -> None:
        self.users: dict[UUID, User] = {}

    def save(self, user: User) -> None:
        self.users[user.id] = user

    def get_by_id(self, user_id: UUID) -> User | None:
        return self.users.get(user_id)

    def get_by_google_sub(self, google_sub: str) -> User | None:
        return next((u for u in self.users.values() if u.google_sub == google_sub), None)

    def get_by_email(self, email: str) -> User | None:
        clean = email.strip().lower()
        return next((u for u in self.users.values() if u.email == clean), None)

    def delete(self, user_id: UUID) -> None:
        self.users.pop(user_id, None)


class FakeDeckRepository:
    """Repositório em memória de baralhos hierárquicos."""

    def __init__(self) -> None:
        self.decks: dict[UUID, Deck] = {}

    def save(self, deck: Deck) -> Deck:
        self.decks[deck.id] = deck
        return deck

    def get_by_id(self, deck_id: UUID) -> Deck | None:
        return self.decks.get(deck_id)

    def list_by_owner(self, owner_id: UUID) -> list[Deck]:
        return [d for d in self.decks.values() if d.owner_id == owner_id]

    def get_descendant_ids(self, owner_id: UUID, deck_id: UUID) -> list[UUID]:
        all_decks = self.list_by_owner(owner_id)
        by_parent: dict[UUID | None, list[UUID]] = {}
        for d in all_decks:
            by_parent.setdefault(d.parent_id, []).append(d.id)
        result: list[UUID] = []
        queue = [deck_id]
        seen: set[UUID] = set()
        while queue:
            cur = queue.pop(0)
            if cur in seen:
                continue
            seen.add(cur)
            result.append(cur)
            queue.extend(by_parent.get(cur, []))
        return result

    def exists_sibling_by_name(
        self,
        owner_id: UUID,
        parent_id: UUID | None,
        name: str,
        exclude_id: UUID | None = None,
    ) -> bool:
        target = name.strip().lower()
        return any(
            d.owner_id == owner_id
            and d.parent_id == parent_id
            and d.name.lower() == target
            and (exclude_id is None or d.id != exclude_id)
            for d in self.decks.values()
        )

    def delete(self, deck_id: UUID) -> None:
        owner = self.decks[deck_id].owner_id if deck_id in self.decks else None
        ids = self.get_descendant_ids(owner, deck_id) if owner is not None else [deck_id]
        for did in ids:
            self.decks.pop(did, None)


class FakeFlashcardRepository:
    """Repositório em memória de Flashcards FSRS."""

    def __init__(self) -> None:
        self.cards: dict[UUID, Flashcard] = {}

    def save(self, flashcard: Flashcard) -> Flashcard:
        self.cards[flashcard.id] = flashcard
        return flashcard

    def save_all(self, flashcards: list[Flashcard]) -> list[Flashcard]:
        for fc in flashcards:
            self.cards[fc.id] = fc
        return flashcards

    def get_by_id(self, flashcard_id: UUID) -> Flashcard | None:
        return self.cards.get(flashcard_id)

    def delete(self, flashcard_id: UUID) -> None:
        self.cards.pop(flashcard_id, None)

    def list_by_owner(self, owner_id: UUID) -> list[Flashcard]:
        return [c for c in self.cards.values() if c.owner_id == owner_id]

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
        d_set = set(deck_ids)
        items = [c for c in self.cards.values() if c.owner_id == owner_id and c.deck_id in d_set]
        if state:
            items = [c for c in items if c.state == state.strip().upper()]
        if suspended is not None:
            items = [c for c in items if c.is_suspended == suspended]
        if tag:
            t_low = tag.strip().lower()
            items = [c for c in items if any(t.lower() == t_low for t in c.tags)]
        if query:
            q_low = query.strip().lower()
            items = [
                c
                for c in items
                if q_low in c.front_text.lower()
                or q_low in c.back_text.lower()
                or any(q_low in t.lower() for t in c.tags)
            ]
        return items[offset : offset + limit]

    def count_stats_by_deck(self, owner_id: UUID, now: datetime) -> dict[UUID, dict[str, int]]:
        stats: dict[UUID, dict[str, int]] = {}
        for c in self.cards.values():
            if c.owner_id != owner_id:
                continue
            b = stats.setdefault(
                c.deck_id,
                {"new": 0, "learning": 0, "review": 0, "total": 0, "suspended": 0},
            )
            b["total"] += 1
            if c.is_suspended:
                b["suspended"] += 1
            elif c.state == "NEW":
                b["new"] += 1
            elif c.state in ("LEARNING", "RELEARNING"):
                b["learning"] += 1
            elif c.state == "REVIEW" and c.due_at <= now:
                b["review"] += 1
        return stats

    def get_study_candidates(
        self, owner_id: UUID, deck_ids: list[UUID], learn_ahead_cutoff: datetime
    ) -> list[Flashcard]:
        d_set = set(deck_ids)
        return [
            c
            for c in self.cards.values()
            if c.owner_id == owner_id
            and c.deck_id in d_set
            and not c.is_suspended
            and (c.state == "NEW" or c.due_at <= learn_ahead_cutoff)
        ]


class FakeKnowledgeSourceRepository:
    """Repositório em memória de KnowledgeSources vinculados a Nós."""

    def __init__(self) -> None:
        self.sources: dict[UUID, KnowledgeSource] = {}

    def save(self, source: KnowledgeSource) -> KnowledgeSource:
        self.sources[source.id] = source
        return source

    def get_by_id(self, source_id: UUID) -> KnowledgeSource | None:
        return self.sources.get(source_id)

    def list_by_node(self, node_id: UUID) -> list[KnowledgeSource]:
        return [s for s in self.sources.values() if s.node_id == node_id]

    def delete(self, source_id: UUID) -> bool:
        return self.sources.pop(source_id, None) is not None


class FakeStudyMapRepository:
    """Repositório em memória de StudyMaps."""

    def __init__(self) -> None:
        self.maps: dict[UUID, StudyMap] = {}

    def get_by_id(self, map_id: UUID) -> StudyMap | None:
        return self.maps.get(map_id)

    def list_by_owner(self, owner_id: UUID) -> list[StudyMap]:
        return [m for m in self.maps.values() if m.owner_id == owner_id]

    def save(self, study_map: StudyMap) -> StudyMap:
        self.maps[study_map.id] = study_map
        return study_map

    def delete(self, map_id: UUID) -> None:
        self.maps.pop(map_id, None)


class FakeStudyNodeRepository:
    """Repositório em memória de StudyNodes."""

    def __init__(self) -> None:
        self.nodes: dict[UUID, StudyNode] = {}

    def get_by_id(self, node_id: UUID) -> StudyNode | None:
        return self.nodes.get(node_id)

    def list_by_map(self, map_id: UUID) -> list[StudyNode]:
        return [n for n in self.nodes.values() if n.map_id == map_id]

    def save(self, node: StudyNode) -> StudyNode:
        self.nodes[node.id] = node
        return node

    def update_positions_batch(self, positions: list[tuple[UUID, float, float]]) -> None:
        for nid, x, y in positions:
            if nid in self.nodes:
                self.nodes[nid].update_position(x, y)

    def delete(self, node_id: UUID) -> None:
        self.nodes.pop(node_id, None)


class FakeStudyEdgeRepository:
    """Repositório em memória de StudyEdges."""

    def __init__(self) -> None:
        self.edges: dict[UUID, StudyEdge] = {}

    def list_by_map(self, map_id: UUID) -> list[StudyEdge]:
        return [e for e in self.edges.values() if e.map_id == map_id]

    def get_by_id(self, edge_id: UUID) -> StudyEdge | None:
        return self.edges.get(edge_id)

    def save(self, edge: StudyEdge) -> StudyEdge:
        self.edges[edge.id] = edge
        return edge

    def update(self, edge: StudyEdge) -> StudyEdge:
        self.edges[edge.id] = edge
        return edge

    def update_edge(self, edge: StudyEdge) -> StudyEdge:
        return self.update(edge)

    def delete(self, edge_id: UUID) -> None:
        self.edges.pop(edge_id, None)


class FakeQuestionRepository:
    """Repositório em memória de Perguntas Abertas."""

    def __init__(self) -> None:
        self.questions: dict[UUID, Question] = {}

    def save(self, question: Question) -> None:
        self.questions[question.id] = question

    def get_by_id(self, question_id: UUID) -> Question | None:
        return self.questions.get(question_id)

    def list_by_node(self, node_id: UUID) -> list[Question]:
        return [q for q in self.questions.values() if q.node_id == node_id]

    def list_by_owner(self, owner_id: UUID) -> list[Question]:
        return [q for q in self.questions.values() if q.owner_id == owner_id]

    def delete(self, question_id: UUID) -> None:
        self.questions.pop(question_id, None)


class FakeQuestionProgressRepository:
    """Repositório em memória de UserQuestionProgress."""

    def __init__(
        self,
        question_repo: FakeQuestionRepository,
        node_repo: FakeStudyNodeRepository,
        map_repo: FakeStudyMapRepository,
    ) -> None:
        self.progresses: dict[tuple[UUID, UUID], UserQuestionProgress] = {}
        self._q_repo = question_repo
        self._node_repo = node_repo
        self._map_repo = map_repo

    def save(self, progress: UserQuestionProgress) -> None:
        self.progresses[(progress.user_id, progress.question_id)] = progress

    def get_by_user_and_question(
        self, user_id: UUID, question_id: UUID
    ) -> UserQuestionProgress | None:
        return self.progresses.get((user_id, question_id))

    def get_due_questions(
        self,
        user_id: UUID,
        now: datetime,
        learn_ahead_cutoff: datetime,
        map_id: UUID | None = None,
        node_id: UUID | None = None,
        limit: int = 50,
    ) -> list[DueQuestionItemDTO]:
        items: list[DueQuestionItemDTO] = []
        for (uid, qid), prog in self.progresses.items():
            if uid != user_id:
                continue
            if prog.state != "NEW" and prog.due_at > learn_ahead_cutoff:
                continue
            q = self._q_repo.get_by_id(qid)
            if q is None:
                continue
            node = self._node_repo.get_by_id(q.node_id)
            if node is None:
                continue
            smap = self._map_repo.get_by_id(node.map_id)
            if smap is None:
                continue
            if map_id is not None and smap.id != map_id:
                continue
            if node_id is not None and node.id != node_id:
                continue
            items.append(
                DueQuestionItemDTO(
                    question_id=q.id,
                    map_id=smap.id,
                    node_id=node.id,
                    map_title=smap.title,
                    node_title=node.title,
                    prompt=q.prompt,
                    expected_answer=q.expected_answer,
                    state=prog.state,
                    stability=prog.stability,
                    difficulty=prog.difficulty,
                    current_level=prog.current_level,
                    due_at=prog.due_at,
                    preview_intervals=FSRSSchedulerService.preview_intervals(
                        prog.fsrs_state(), now
                    ),
                    can_edit=smap.owner_id == user_id,
                )
            )
        return items[:limit]

    def count_due_questions(
        self, user_id: UUID, now: datetime, learn_ahead_cutoff: datetime | None = None
    ) -> int:
        cutoff = learn_ahead_cutoff if learn_ahead_cutoff is not None else now
        return sum(
            1
            for (uid, _), p in self.progresses.items()
            if uid == user_id and (p.state == "NEW" or p.due_at <= cutoff)
        )

    def get_next_review_date(self, user_id: UUID, now: datetime) -> datetime | None:
        futures = [
            p.due_at
            for (uid, _), p in self.progresses.items()
            if uid == user_id and p.state != "NEW" and p.due_at > now
        ]
        return min(futures) if futures else None

    def initialize_progress_for_questions(
        self, user_id: UUID, question_ids: list[UUID], initial_due: datetime
    ) -> None:
        for qid in question_ids:
            if (user_id, qid) not in self.progresses:
                self.save(
                    UserQuestionProgress(
                        user_id=user_id, question_id=qid, state="NEW", due_at=initial_due
                    )
                )

    def list_by_user(self, user_id: UUID) -> list[UserQuestionProgress]:
        return [p for (uid, _), p in self.progresses.items() if uid == user_id]

    def get_by_questions(
        self, user_id: UUID, question_ids: list[UUID]
    ) -> dict[UUID, UserQuestionProgress]:
        q_set = set(question_ids)
        return {
            qid: p for (uid, qid), p in self.progresses.items() if uid == user_id and qid in q_set
        }


class FakeReviewAuditRepository:
    """Repositório em memória de Auditoria Histórica e Undo."""

    def __init__(self) -> None:
        self.logs: list[ReviewAuditLog] = []

    def save(self, log: ReviewAuditLog) -> None:
        self.logs.append(log)

    def _filtered(
        self,
        user_id: UUID,
        item_type: str | None = None,
        deck_id: UUID | None = None,
        map_id: UUID | None = None,
    ) -> list[ReviewAuditLog]:
        items = [log for log in self.logs if log.user_id == user_id and not log.is_undone]
        if item_type:
            items = [log for log in items if log.item_type == item_type]
        if deck_id:
            items = [log for log in items if log.deck_id == deck_id]
        if map_id:
            items = [log for log in items if log.map_id == map_id]
        items.sort(
            key=lambda log: log.logged_at or datetime.min.replace(tzinfo=UTC),
            reverse=True,
        )
        return items

    def list_by_user(
        self,
        user_id: UUID,
        limit: int = 50,
        offset: int = 0,
        item_type: str | None = None,
        deck_id: UUID | None = None,
        map_id: UUID | None = None,
    ) -> list[ReviewAuditLog]:
        return self._filtered(user_id, item_type, deck_id, map_id)[offset : offset + limit]

    def count_by_user(
        self,
        user_id: UUID,
        item_type: str | None = None,
        deck_id: UUID | None = None,
        map_id: UUID | None = None,
    ) -> int:
        return len(self._filtered(user_id, item_type, deck_id, map_id))

    def get_all_by_user(self, user_id: UUID) -> list[ReviewAuditLog]:
        return [log for log in self.logs if log.user_id == user_id]

    def stream_by_user(self, user_id: UUID, chunk_size: int = 1000) -> Iterator[ReviewAuditLog]:
        _ = chunk_size
        yield from self.get_all_by_user(user_id)

    def get_active_dates_count(self, user_id: UUID) -> int:
        return len(
            {log.review_date for log in self.logs if log.user_id == user_id and not log.is_undone}
        )

    def count_today_flashcard_reviews_by_deck(
        self, user_id: UUID, review_date: date
    ) -> dict[UUID, tuple[int, int]]:
        counts: dict[UUID, list[int]] = {}
        for log in self.logs:
            if (
                log.user_id == user_id
                and log.item_type == "FLASHCARD"
                and log.review_date == review_date
                and not log.is_undone
                and log.deck_id is not None
            ):
                pair = counts.setdefault(log.deck_id, [0, 0])
                if log.state_before == "NEW":
                    pair[0] += 1
                elif log.state_before == "REVIEW":
                    pair[1] += 1
        return {did: (p[0], p[1]) for did, p in counts.items()}

    def get_last_undoable_flashcard_review(
        self, user_id: UUID, deck_ids: list[UUID] | None = None
    ) -> ReviewAuditLog | None:
        candidates = [
            log
            for log in self.logs
            if log.user_id == user_id
            and log.item_type == "FLASHCARD"
            and not log.is_undone
            and log.flashcard_id is not None
            and (not deck_ids or log.deck_id in deck_ids)
        ]
        if not candidates:
            return None
        candidates.sort(
            key=lambda log: log.logged_at or datetime.min.replace(tzinfo=UTC),
            reverse=True,
        )
        return candidates[0]

    def mark_undone(self, log_id: UUID) -> None:
        self.logs = [
            replace(item, is_undone=True) if item.id == log_id else item for item in self.logs
        ]


class FakeGoogleAuthClient:
    """Cliente OAuth Google em memória."""

    def __init__(self, user_info: GoogleUserInfoDTO | None = None) -> None:
        self.user_info = user_info or GoogleUserInfoDTO(
            sub="google-sub-1",
            email="student@example.com",
            name="Estudante",
            avatar_url="https://example.com/avatar.png",
        )

    def get_authorization_url(self, state: str, redirect_uri: str) -> str:
        return f"https://accounts.google.com/o/oauth2/v2/auth?state={state}&redirect_uri={redirect_uri}"

    def exchange_code_for_user_info(self, code: str, redirect_uri: str) -> GoogleUserInfoDTO:
        _ = (code, redirect_uri)
        return self.user_info

    def verify_id_token(self, id_token: str) -> GoogleUserInfoDTO:
        _ = id_token
        return self.user_info


class FakeSessionTokenService:
    """Serviço de token em memória."""

    def create_session_token(self, user_id: UUID, email: str) -> str:
        return f"tok:{user_id}:{email}"

    def verify_session_token(self, token: str) -> SessionPayloadDTO | None:
        if not token.startswith("tok:"):
            return None
        _, uid_str, email = token.split(":", 2)
        return SessionPayloadDTO(user_id=UUID(uid_str), email=email, iat=100, exp=9999999999)

    def create_oauth_state(self, next_url: str = "") -> str:
        return f"state:{next_url}"

    def verify_oauth_state(self, state: str) -> str | None:
        if not state.startswith("state:"):
            return None
        return state.split(":", 1)[1]
