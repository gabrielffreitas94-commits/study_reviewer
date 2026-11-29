"""Controladores Web SSR/HTMX de Crônicas FSRS, Retenção e Auditoria Histórica."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, StreamingResponse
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
from src.adapters.web.templating import get_nav_badges, templates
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

web_performance_router = APIRouter()


@web_performance_router.get("/performance", response_class=HTMLResponse)
def performance_hub_page(
    request: Request,
    item_type: str | None = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Renderiza a Central de Crônicas FSRS (Retenção Real, Previsão 7d e Auditoria)."""
    audit_repo = SqlAlchemyReviewAuditRepository(db)
    stats = GetUserStudyStatisticsUseCase(
        audit_repo=audit_repo,
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        clock_service=system_clock,
    ).execute(current_user.id)

    logs = ListUserReviewAuditLogsUseCase(audit_repo=audit_repo).execute(
        user_id=current_user.id,
        page=1,
        page_size=20,
        item_type=item_type or None,
    )
    badges = get_nav_badges(db, current_user.id)

    return templates.TemplateResponse(
        request=request,
        name="performance/performance_hub.html",
        context={
            "current_user": current_user,
            "stats": stats,
            "audit_logs": logs,
            "filter_item_type": item_type or "",
            "active_tab": "performance",
            **badges,
        },
    )


@web_performance_router.get("/performance/audit-logs", response_class=HTMLResponse)
def performance_audit_logs_partial(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    item_type: str | None = Query(None),
    deck_id: Annotated[UUID | None, Query()] = None,
    map_id: Annotated[UUID | None, Query()] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Retorna tabela paginada de auditoria FSRS para atualização parcial via HTMX."""
    logs = ListUserReviewAuditLogsUseCase(audit_repo=SqlAlchemyReviewAuditRepository(db)).execute(
        user_id=current_user.id,
        page=page,
        page_size=page_size,
        item_type=item_type or None,
        deck_id=deck_id,
        map_id=map_id,
    )
    return templates.TemplateResponse(
        request=request,
        name="performance/_audit_table_partial.html",
        context={
            "current_user": current_user,
            "audit_logs": logs,
            "filter_item_type": item_type or "",
        },
    )


@web_performance_router.get("/performance/export")
def performance_export_web(
    format: str = Query("csv"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Dispara download de portabilidade CSV/JSON direto da interface Crônicas."""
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
