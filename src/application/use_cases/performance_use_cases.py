"""Casos de uso de Crônicas/Desempenho FSRS, Auditoria Histórica e Exportação LGPD."""

import csv
import io
import json
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, date, datetime
from math import ceil
from uuid import UUID

from src.application.dto.performance_dto import (
    CollectionPerformanceDTO,
    DailyActivityDataPointDTO,
    DailyMatureDataPointDTO,
    ExportDataChunkDTO,
    ForecastDayDTO,
    PaginatedAuditLogsDTO,
    ReviewAuditLogDTO,
    UserStatisticsDTO,
)
from src.application.ports.repositories import (
    IClockService,
    IDeckRepository,
    IFlashcardRepository,
    IQuestionProgressRepository,
    IQuestionRepository,
    IReviewAuditRepository,
    IStudyMapRepository,
    IStudyNodeRepository,
    IUserRepository,
)
from src.domain.exceptions import DomainValidationError
from src.domain.services import StudyStatisticsCalculatorService


def _sanitize_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


class GetUserStudyStatisticsUseCase:
    """Calcula KPIs unificados FSRS-4.5 combinando Flashcards e Perguntas Abertas."""

    def __init__(
        self,
        audit_repo: IReviewAuditRepository,
        progress_repo: IQuestionProgressRepository,
        flashcard_repo: IFlashcardRepository | None = None,
        clock_service: IClockService | None = None,
    ) -> None:
        self._audit_repo = audit_repo
        self._progress_repo = progress_repo
        self._flashcard_repo = flashcard_repo
        self._clock = clock_service

    def execute(self, user_id: UUID) -> UserStatisticsDTO:
        """Consolida métricas FSRS e previsão dos próximos 7 dias."""
        logs = self._audit_repo.get_all_by_user(user_id)
        progresses = self._progress_repo.list_by_user(user_id)
        flashcards = self._flashcard_repo.list_by_owner(user_id) if self._flashcard_repo else []
        ref_date = self._clock.today() if self._clock is not None else datetime.now(UTC).date()

        computed = StudyStatisticsCalculatorService.compute_metrics(
            logs=logs,
            progresses=progresses,
            flashcards=flashcards,
            reference_date=ref_date,
        )

        daily_counts = Counter(log.review_date for log in logs if not log.is_undone)
        activity_timeline = [
            DailyActivityDataPointDTO(date=d, reviews_count=daily_counts[d])
            for d in sorted(daily_counts.keys())
        ]

        return UserStatisticsDTO(
            true_retention_rate=computed.true_retention_rate,
            mature_items_count=computed.mature_items_count,
            young_items_count=computed.young_items_count,
            new_items_count=computed.new_items_count,
            flashcards_mature_count=computed.flashcards_mature_count,
            questions_mature_count=computed.questions_mature_count,
            total_reviews_count=computed.total_reviews_count,
            active_days_count=computed.active_days_count,
            srs_distribution=computed.srs_distribution,
            forecast_next_7_days=[
                ForecastDayDTO(date=d, due_count=cnt)
                for d, cnt in sorted(computed.forecast_next_7_days.items())
            ],
            collection_performances=[
                CollectionPerformanceDTO(
                    collection_name=cp.collection_name,
                    total_reviews=cp.total_reviews,
                    passed_reviews=cp.passed_reviews,
                    retention_rate=cp.retention_rate,
                )
                for cp in computed.collection_performances
            ],
            mature_evolution_timeline=[
                DailyMatureDataPointDTO(date=pt.date, mature_count=pt.mature_count)
                for pt in computed.mature_evolution_timeline
            ],
            reviews_activity_timeline=activity_timeline,
        )


class ListUserReviewAuditLogsUseCase:
    """Lista logs históricos FSRS paginados com filtros por tipo/baralho/árvore."""

    def __init__(self, audit_repo: IReviewAuditRepository) -> None:
        self._audit_repo = audit_repo

    def execute(
        self,
        user_id: UUID,
        page: int = 1,
        page_size: int = 20,
        item_type: str | None = None,
        deck_id: UUID | None = None,
        map_id: UUID | None = None,
    ) -> PaginatedAuditLogsDTO:
        """Retorna página do histórico de revisões ordenadas da mais recente para a mais antiga."""
        safe_page = max(1, page)
        safe_size = max(1, min(100, page_size))
        offset = (safe_page - 1) * safe_size

        total_items = self._audit_repo.count_by_user(
            user_id=user_id,
            item_type=item_type,
            deck_id=deck_id,
            map_id=map_id,
        )
        total_pages = max(1, ceil(total_items / safe_size)) if total_items > 0 else 1

        logs = self._audit_repo.list_by_user(
            user_id=user_id,
            limit=safe_size,
            offset=offset,
            item_type=item_type,
            deck_id=deck_id,
            map_id=map_id,
        )

        items = [
            ReviewAuditLogDTO(
                id=log.id,
                item_type=log.item_type,
                flashcard_id=log.flashcard_id,
                question_id=log.question_id,
                deck_id=log.deck_id,
                map_id=log.map_id,
                node_id=log.node_id,
                historical_collection_name=log.historical_collection_name,
                historical_topic_name=log.historical_topic_name,
                review_date=log.review_date,
                rating=log.rating,
                state_before=log.state_before,
                state_after=log.state_after,
                stability_before=log.stability_before,
                stability_after=log.stability_after,
                difficulty_before=log.difficulty_before,
                difficulty_after=log.difficulty_after,
                level_before=log.level_before,
                level_after=log.level_after,
                is_promoted=log.level_after > log.level_before,
                is_regressed=log.level_after < log.level_before,
                evaluation_mode=log.evaluation_mode,
                logged_at=log.logged_at,
            )
            for log in logs
        ]

        return PaginatedAuditLogsDTO(
            items=items,
            page=safe_page,
            page_size=safe_size,
            total_items=total_items,
            total_pages=total_pages,
        )


class ExportUserDataUseCase:
    """Exporta em streaming dados completos do estudante (LGPD Art. 18)."""

    def __init__(
        self,
        audit_repo: IReviewAuditRepository,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        question_repo: IQuestionRepository,
        progress_repo: IQuestionProgressRepository,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        user_repo: IUserRepository | None = None,
    ) -> None:
        self._audit_repo = audit_repo
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._question_repo = question_repo
        self._progress_repo = progress_repo
        self._map_repo = map_repo
        self._node_repo = node_repo
        self._user_repo = user_repo

    def execute(self, user_id: UUID, export_format: str = "json") -> ExportDataChunkDTO:
        """Gera fluxo CSV ou JSON com baralhos, flashcards, questões e histórico FSRS."""
        fmt = export_format.strip().lower()
        if fmt not in ("csv", "json"):
            raise DomainValidationError("Formato de exportação inválido. Escolha 'csv' ou 'json'.")

        today_str = date.today().isoformat()
        if fmt == "csv":
            return ExportDataChunkDTO(
                filename=f"study_reviewer_fsrs_{today_str}.csv",
                media_type="text/csv; charset=utf-8",
                content=self._stream_csv(user_id),
            )
        return ExportDataChunkDTO(
            filename=f"study_reviewer_export_{today_str}.json",
            media_type="application/json; charset=utf-8",
            content=self._stream_json(user_id),
        )

    def _stream_csv(self, user_id: UUID) -> Iterator[str]:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "record_type",
                "id",
                "collection",
                "topic_or_deck",
                "front_or_prompt",
                "back_or_answer",
                "fsrs_state",
                "stability_days",
                "difficulty",
                "rating",
                "due_or_date",
                "evaluation_mode",
            ]
        )
        yield buf.getvalue()
        buf.seek(0)
        buf.truncate(0)

        decks_by_id = {d.id: d for d in self._deck_repo.list_by_owner(user_id)}
        for card in self._flashcard_repo.list_by_owner(user_id):
            deck_name = decks_by_id[card.deck_id].name if card.deck_id in decks_by_id else ""
            writer.writerow(
                [
                    "FLASHCARD",
                    str(card.id),
                    _sanitize_csv_cell(deck_name),
                    _sanitize_csv_cell(",".join(card.tags)),
                    _sanitize_csv_cell(card.front_text),
                    _sanitize_csv_cell(card.back_text),
                    card.state,
                    f"{card.stability:.2f}",
                    f"{card.difficulty:.2f}",
                    "",
                    card.due_at.isoformat(),
                    "ANKI_FSRS",
                ]
            )
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)

        maps_by_id = {m.id: m for m in self._map_repo.list_by_owner(user_id)}
        nodes_by_id = {}
        for m_id in maps_by_id:
            for node in self._node_repo.list_by_map(m_id):
                nodes_by_id[node.id] = node
        prog_by_q = {p.question_id: p for p in self._progress_repo.list_by_user(user_id)}

        for q in self._question_repo.list_by_owner(user_id):
            study_node = nodes_by_id.get(q.node_id)
            map_title = (
                maps_by_id[study_node.map_id].title
                if study_node and study_node.map_id in maps_by_id
                else ""
            )
            node_title = study_node.title if study_node else ""
            prog = prog_by_q.get(q.id)
            writer.writerow(
                [
                    "QUESTION",
                    str(q.id),
                    _sanitize_csv_cell(map_title),
                    _sanitize_csv_cell(node_title),
                    _sanitize_csv_cell(q.prompt),
                    _sanitize_csv_cell(q.expected_answer),
                    prog.state if prog else "NEW",
                    f"{prog.stability:.2f}" if prog else "0.00",
                    f"{prog.difficulty:.2f}" if prog else "0.00",
                    "",
                    prog.due_at.isoformat() if prog else "",
                    "ANKI_FSRS",
                ]
            )
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)

        for log in self._audit_repo.stream_by_user(user_id):
            writer.writerow(
                [
                    f"AUDIT_{log.item_type}",
                    str(log.id),
                    _sanitize_csv_cell(log.historical_collection_name),
                    _sanitize_csv_cell(log.historical_topic_name),
                    "",
                    "",
                    f"{log.state_before}->{log.state_after}",
                    f"{log.stability_after:.2f}",
                    f"{log.difficulty_after:.2f}",
                    str(log.rating),
                    log.review_date.isoformat(),
                    _sanitize_csv_cell(log.evaluation_mode),
                ]
            )
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)

    def _stream_json(self, user_id: UUID) -> Iterator[str]:
        user = self._user_repo.get_by_id(user_id) if self._user_repo else None
        decks = self._deck_repo.list_by_owner(user_id)
        flashcards = self._flashcard_repo.list_by_owner(user_id)
        questions = self._question_repo.list_by_owner(user_id)
        progresses = self._progress_repo.list_by_user(user_id)

        payload_head = {
            "exported_at": datetime.now(UTC).isoformat(),
            "algorithm": "FSRS-4.5",
            "user": (
                {
                    "id": str(user.id),
                    "email": user.email,
                    "name": user.name,
                    "created_at": user.created_at.isoformat(),
                }
                if user is not None
                else {"id": str(user_id)}
            ),
            "decks": [
                {
                    "id": str(d.id),
                    "name": d.name,
                    "parent_id": str(d.parent_id) if d.parent_id else None,
                    "desired_retention": d.desired_retention,
                    "new_cards_per_day": d.new_cards_per_day,
                    "max_reviews_per_day": d.max_reviews_per_day,
                }
                for d in decks
            ],
            "flashcards": [
                {
                    "id": str(c.id),
                    "deck_id": str(c.deck_id),
                    "front_text": c.front_text,
                    "back_text": c.back_text,
                    "tags": list(c.tags),
                    "state": c.state,
                    "stability": c.stability,
                    "difficulty": c.difficulty,
                    "due_at": c.due_at.isoformat(),
                    "is_suspended": c.is_suspended,
                }
                for c in flashcards
            ],
            "questions": [
                {
                    "id": str(q.id),
                    "node_id": str(q.node_id),
                    "prompt": q.prompt,
                    "expected_answer": q.expected_answer,
                }
                for q in questions
            ],
            "question_progress": [
                {
                    "question_id": str(p.question_id),
                    "state": p.state,
                    "stability": p.stability,
                    "difficulty": p.difficulty,
                    "due_at": p.due_at.isoformat(),
                }
                for p in progresses
            ],
        }

        head_str = json.dumps(payload_head, ensure_ascii=False)
        yield head_str[:-1] + ', "review_audit_logs": ['

        first = True
        for log in self._audit_repo.stream_by_user(user_id):
            row = json.dumps(
                {
                    "id": str(log.id),
                    "item_type": log.item_type,
                    "collection": log.historical_collection_name,
                    "topic": log.historical_topic_name,
                    "review_date": log.review_date.isoformat(),
                    "rating": log.rating,
                    "state_before": log.state_before,
                    "state_after": log.state_after,
                    "stability_after": log.stability_after,
                    "difficulty_after": log.difficulty_after,
                    "is_undone": log.is_undone,
                },
                ensure_ascii=False,
            )
            if first:
                yield row
                first = False
            else:
                yield "," + row

        yield "]}"
