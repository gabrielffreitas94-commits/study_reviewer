"""Controladores Web SSR/HTMX para a Fila de Provações Abertas (FSRS-4.5)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyQuestionProgressRepository,
    SqlAlchemyQuestionRepository,
    SqlAlchemyReviewAuditRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
)
from src.adapters.web.templating import get_nav_badges, templates
from src.application.dto.question_dto import ReviewQuestionInputDTO
from src.application.use_cases.question_use_cases import (
    DeleteQuestionUseCase,
    GetDueQuestionsUseCase,
    ReviewQuestionUseCase,
)
from src.domain.entities import User
from src.domain.exceptions import (
    DomainValidationError,
    QuestionNotDueError,
    QuestionNotFoundError,
    ResourceOwnershipError,
)
from src.infrastructure.clock import system_clock
from src.infrastructure.database import get_db
from src.infrastructure.security.dependencies import get_current_user

web_question_router = APIRouter()


@web_question_router.get("/questions/study", response_model=None)
def study_questions_page(
    request: Request,
    map_id: Annotated[UUID | None, Query()] = None,
    node_id: Annotated[UUID | None, Query()] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Renderiza a arena de Provações Abertas pendentes com motor FSRS-4.5."""
    progress_repo = SqlAlchemyQuestionProgressRepository(db)
    question_repo = SqlAlchemyQuestionRepository(db)
    map_repo = SqlAlchemyStudyMapRepository(db)

    due_items = GetDueQuestionsUseCase(
        progress_repo=progress_repo,
        clock_service=system_clock,
    ).execute(
        user_id=current_user.id,
        map_id=map_id,
        node_id=node_id,
        limit=50,
    )

    badges = get_nav_badges(db, current_user.id)
    has_any_questions = bool(question_repo.list_by_owner(current_user.id))
    next_review = progress_repo.get_next_review_date(current_user.id, system_clock.now())
    study_maps = map_repo.list_by_owner(current_user.id)

    return templates.TemplateResponse(
        request=request,
        name="questions/study.html",
        context={
            "current_user": current_user,
            "due_items": due_items,
            "card": due_items[0] if due_items else None,
            "total_due": len(due_items),
            "current_num": 1 if due_items else 0,
            "has_any_questions": has_any_questions,
            "next_review_at": next_review,
            "study_maps": study_maps,
            "selected_map_id": str(map_id) if map_id else "",
            "selected_node_id": str(node_id) if node_id else "",
            "active_tab": "questions",
            **badges,
        },
    )


@web_question_router.post("/questions/{question_id}/review", response_model=None)
def review_question_web(
    request: Request,
    question_id: UUID,
    rating: Annotated[int, Form(...)],
    student_answer: Annotated[str | None, Form()] = None,
    evaluation_mode: Annotated[str, Form()] = "MANUAL",
    map_id: Annotated[str | None, Form()] = None,
    node_id: Annotated[str | None, Form()] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Processa revisão FSRS-4.5 via HTMX e retorna o próximo card ou Inbox Zero."""
    progress_repo = SqlAlchemyQuestionProgressRepository(db)
    use_case = ReviewQuestionUseCase(
        question_repo=SqlAlchemyQuestionRepository(db),
        progress_repo=progress_repo,
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        map_repo=SqlAlchemyStudyMapRepository(db),
        clock_service=system_clock,
    )

    try:
        result = use_case.execute(
            user_id=current_user.id,
            input_dto=ReviewQuestionInputDTO(
                question_id=question_id,
                rating=rating,
                student_answer=student_answer,
                evaluation_mode=evaluation_mode,
            ),
        )
        db.commit()
    except (QuestionNotDueError, DomainValidationError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except QuestionNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    parsed_map = UUID(map_id) if map_id and map_id.strip() else None
    parsed_node = UUID(node_id) if node_id and node_id.strip() else None
    remaining = GetDueQuestionsUseCase(
        progress_repo=progress_repo,
        clock_service=system_clock,
    ).execute(
        user_id=current_user.id,
        map_id=parsed_map,
        node_id=parsed_node,
        limit=50,
    )

    next_review = progress_repo.get_next_review_date(current_user.id, system_clock.now())
    badges = get_nav_badges(db, current_user.id)

    if not remaining:
        return templates.TemplateResponse(
            request=request,
            name="questions/partials/inbox_zero.html",
            context={
                "current_user": current_user,
                "next_review_at": next_review,
                "last_feedback": (
                    f"Revisão registrada: próximo encontro em {result.interval_label}"
                ),
                **badges,
            },
        )

    return templates.TemplateResponse(
        request=request,
        name="questions/partials/question_card.html",
        context={
            "current_user": current_user,
            "card": remaining[0],
            "total_due": len(remaining),
            "current_num": 1,
            "selected_map_id": str(parsed_map) if parsed_map else "",
            "selected_node_id": str(parsed_node) if parsed_node else "",
            "last_feedback": f"Próxima revisão em {result.interval_label}",
            **badges,
        },
    )


@web_question_router.delete("/questions/{question_id}", response_model=None)
def delete_question_web(
    question_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Exclui Pergunta Aberta via UI web verificando posse."""
    try:
        DeleteQuestionUseCase(question_repo=SqlAlchemyQuestionRepository(db)).execute(
            user_id=current_user.id,
            question_id=question_id,
        )
        db.commit()
    except QuestionNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_200_OK)
