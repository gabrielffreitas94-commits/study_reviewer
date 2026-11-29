"""Controladores REST para Crônicas FSRS Unificadas, Auditoria e Exportação LGPD."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyDeckRepository,
    SqlAlchemyFlashcardRepository,
    SqlAlchemyQuestionProgressRepository,
    SqlAlchemyQuestionRepository,
    SqlAlchemyReviewAuditRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
    SqlAlchemyUserRepository,
)
from src.application.dto.performance_dto import PaginatedAuditLogsDTO, UserStatisticsDTO
from src.application.use_cases.performance_use_cases import (
    ExportUserDataUseCase,
    GetUserStudyStatisticsUseCase,
    ListUserReviewAuditLogsUseCase,
)
from src.domain.entities import User
from src.domain.exceptions import DomainValidationError
from src.infrastructure.clock import system_clock
from src.infrastructure.database import get_db
from src.infrastructure.security.dependencies import get_current_user

api_performance_router = APIRouter(prefix="/api/v1/performance", tags=["Performance & FSRS Audit"])


@api_performance_router.get("/statistics", response_model=UserStatisticsDTO)
def get_performance_statistics_api(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserStatisticsDTO:
    """Retorna métricas FSRS unificadas (Flashcards + Perguntas Abertas)."""
    use_case = GetUserStudyStatisticsUseCase(
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        clock_service=system_clock,
    )
    return use_case.execute(current_user.id)


@api_performance_router.get("/audit-logs", response_model=PaginatedAuditLogsDTO)
def get_audit_logs_api(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    item_type: str | None = Query(None, pattern="^(FLASHCARD|QUESTION)$"),
    deck_id: Annotated[UUID | None, Query()] = None,
    map_id: Annotated[UUID | None, Query()] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedAuditLogsDTO:
    """Retorna histórico paginado de revisões FSRS."""
    use_case = ListUserReviewAuditLogsUseCase(audit_repo=SqlAlchemyReviewAuditRepository(db))
    return use_case.execute(
        user_id=current_user.id,
        page=page,
        page_size=page_size,
        item_type=item_type,
        deck_id=deck_id,
        map_id=map_id,
    )


@api_performance_router.get("/export")
def export_user_data_api(
    format: str = Query("json", pattern="^(csv|json)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Exporta em streaming baralhos, flashcards, questões e histórico FSRS (LGPD)."""
    use_case = ExportUserDataUseCase(
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        question_repo=SqlAlchemyQuestionRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        user_repo=SqlAlchemyUserRepository(db),
    )
    try:
        export_dto = use_case.execute(user_id=current_user.id, export_format=format)
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return StreamingResponse(
        export_dto.content,
        media_type=export_dto.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{export_dto.filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
