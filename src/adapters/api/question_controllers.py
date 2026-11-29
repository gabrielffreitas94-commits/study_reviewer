"""Controladores REST para Perguntas Abertas vinculadas a Nós RPG com motor FSRS-4.5."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyQuestionProgressRepository,
    SqlAlchemyQuestionRepository,
    SqlAlchemyReviewAuditRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
)
from src.application.dto.question_dto import (
    CreateQuestionDTO,
    DueQuestionItemDTO,
    QuestionDTO,
    ReviewQuestionInputDTO,
    ReviewQuestionResultDTO,
    UpdateQuestionDTO,
)
from src.application.use_cases.question_use_cases import (
    CreateQuestionUseCase,
    DeleteQuestionUseCase,
    GetDueQuestionsUseCase,
    GetQuestionByIdUseCase,
    ListQuestionsByNodeUseCase,
    ReviewQuestionUseCase,
    UpdateQuestionUseCase,
)
from src.domain.entities import User
from src.domain.exceptions import (
    DomainValidationError,
    QuestionNotDueError,
    QuestionNotFoundError,
    ResourceOwnershipError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)
from src.infrastructure.clock import system_clock
from src.infrastructure.database import get_db
from src.infrastructure.security.dependencies import get_current_user

api_question_router = APIRouter(prefix="/api/v1", tags=["Questions FSRS"])


class CreateQuestionPayload(BaseModel):
    """Payload de criação de Pergunta Aberta em um Nó RPG."""

    prompt: str = Field(..., min_length=1, max_length=10_000)
    expected_answer: str = Field(..., min_length=1, max_length=10_000)


class UpdateQuestionPayload(BaseModel):
    """Payload de atualização de Pergunta Aberta."""

    prompt: str = Field(..., min_length=1, max_length=10_000)
    expected_answer: str = Field(..., min_length=1, max_length=10_000)


class ReviewQuestionPayload(BaseModel):
    """Payload FSRS-4.5: rating 1=Errei, 2=Difícil, 3=Bom, 4=Fácil."""

    rating: int = Field(..., ge=1, le=4)
    student_answer: str | None = Field(default=None, max_length=10_000)
    evaluation_mode: str = Field(default="MANUAL", max_length=40)


class DueQuestionsResponse(BaseModel):
    """Envelope da fila de perguntas pendentes."""

    count: int
    next_review_at: datetime | None
    items: list[DueQuestionItemDTO]


@api_question_router.get("/questions/due", response_model=DueQuestionsResponse)
def get_due_questions_api(
    map_id: Annotated[UUID | None, Query()] = None,
    node_id: Annotated[UUID | None, Query()] = None,
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DueQuestionsResponse:
    """Retorna fila de Perguntas Abertas pendentes ordenada por prioridade Anki."""
    progress_repo = SqlAlchemyQuestionProgressRepository(db)
    use_case = GetDueQuestionsUseCase(progress_repo=progress_repo, clock_service=system_clock)
    items = use_case.execute(
        user_id=current_user.id,
        map_id=map_id,
        node_id=node_id,
        limit=limit,
    )
    next_review_at = progress_repo.get_next_review_date(current_user.id, system_clock.now())
    return DueQuestionsResponse(
        count=len(items),
        next_review_at=next_review_at,
        items=items,
    )


@api_question_router.post("/questions/{question_id}/review", response_model=ReviewQuestionResultDTO)
def review_question_api(
    question_id: UUID,
    payload: ReviewQuestionPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewQuestionResultDTO:
    """Avalia uma Pergunta Aberta via FSRS-4.5 (botões 1..4) e grava auditoria."""
    use_case = ReviewQuestionUseCase(
        question_repo=SqlAlchemyQuestionRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        map_repo=SqlAlchemyStudyMapRepository(db),
        clock_service=system_clock,
    )
    try:
        res = use_case.execute(
            user_id=current_user.id,
            input_dto=ReviewQuestionInputDTO(
                question_id=question_id,
                rating=payload.rating,
                student_answer=payload.student_answer,
                evaluation_mode=payload.evaluation_mode,
            ),
        )
        db.commit()
        return res
    except (QuestionNotFoundError, StudyNodeNotFoundError, StudyMapNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (QuestionNotDueError, DomainValidationError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_question_router.post(
    "/nodes/{node_id}/questions",
    response_model=QuestionDTO,
    status_code=status.HTTP_201_CREATED,
)
def create_question_api(
    node_id: UUID,
    payload: CreateQuestionPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionDTO:
    """Cria nova Pergunta Aberta em um Nó e inicializa progresso FSRS NEW."""
    use_case = CreateQuestionUseCase(
        question_repo=SqlAlchemyQuestionRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        map_repo=SqlAlchemyStudyMapRepository(db),
        clock_service=system_clock,
    )
    try:
        res = use_case.execute(
            user_id=current_user.id,
            input_dto=CreateQuestionDTO(
                node_id=node_id,
                prompt=payload.prompt,
                expected_answer=payload.expected_answer,
            ),
        )
        db.commit()
        return res
    except (StudyNodeNotFoundError, StudyMapNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_question_router.get("/nodes/{node_id}/questions", response_model=list[QuestionDTO])
def list_questions_by_node_api(
    node_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[QuestionDTO]:
    """Lista todas as perguntas pertencentes a um Nó RPG."""
    use_case = ListQuestionsByNodeUseCase(
        question_repo=SqlAlchemyQuestionRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        map_repo=SqlAlchemyStudyMapRepository(db),
    )
    try:
        return use_case.execute(user_id=current_user.id, node_id=node_id)
    except (StudyNodeNotFoundError, StudyMapNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@api_question_router.get("/questions/{question_id}", response_model=QuestionDTO)
def get_question_by_id_api(
    question_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionDTO:
    """Obtém uma Pergunta Aberta verificando permissão."""
    use_case = GetQuestionByIdUseCase(
        question_repo=SqlAlchemyQuestionRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        map_repo=SqlAlchemyStudyMapRepository(db),
    )
    try:
        return use_case.execute(user_id=current_user.id, question_id=question_id)
    except QuestionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@api_question_router.put("/questions/{question_id}", response_model=QuestionDTO)
def update_question_api(
    question_id: UUID,
    payload: UpdateQuestionPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionDTO:
    """Atualiza enunciado e gabarito de uma Pergunta Aberta."""
    use_case = UpdateQuestionUseCase(question_repo=SqlAlchemyQuestionRepository(db))
    try:
        res = use_case.execute(
            user_id=current_user.id,
            input_dto=UpdateQuestionDTO(
                question_id=question_id,
                prompt=payload.prompt,
                expected_answer=payload.expected_answer,
            ),
        )
        db.commit()
        return res
    except QuestionNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_question_router.delete("/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question_api(
    question_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Exclui uma Pergunta Aberta pertencente ao usuário."""
    use_case = DeleteQuestionUseCase(question_repo=SqlAlchemyQuestionRepository(db))
    try:
        use_case.execute(user_id=current_user.id, question_id=question_id)
        db.commit()
    except QuestionNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
