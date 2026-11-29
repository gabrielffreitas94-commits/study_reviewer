"""Controladores REST para materiais didáticos locais vinculados a Nós RPG."""

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyKnowledgeSourceRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
)
from src.application.dto.knowledge_dto import (
    CreateKnowledgeSourceRequest,
    KnowledgeSourceResponse,
)
from src.application.use_cases.knowledge_use_cases import (
    DeleteKnowledgeSourceUseCase,
    GetNodeKnowledgeSourcesUseCase,
    IngestKnowledgeSourceUseCase,
)
from src.domain.entities import User
from src.domain.exceptions import (
    DomainValidationError,
    EmptyKnowledgeContentError,
    KnowledgeSourceNotFoundError,
    ResourceOwnershipError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)
from src.domain.services import DocumentTextExtractorService
from src.infrastructure.database import get_db
from src.infrastructure.security.dependencies import get_current_user

api_knowledge_router = APIRouter(prefix="/api/v1", tags=["Study Materials"])


class CreateKnowledgePayload(BaseModel):
    """Payload JSON para salvar material didático local vinculado a um Nó."""

    node_id: UUID
    title: str = Field(..., min_length=2, max_length=200)
    content: str = Field(..., min_length=1)
    content_type: str = Field(default="TEXT", max_length=30)


class ExtractedFileResponse(BaseModel):
    """Resultado da extração local de texto de arquivo (PDF/TXT/MD/DOCX)."""

    filename: str
    content_type: str
    char_count: int
    extracted_text: str


@api_knowledge_router.post(
    "/knowledge",
    response_model=KnowledgeSourceResponse,
    status_code=status.HTTP_201_CREATED,
)
def ingest_knowledge_source(
    payload: CreateKnowledgePayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> KnowledgeSourceResponse:
    """Armazena material de apoio local ancorado em um Nó da Árvore."""
    use_case = IngestKnowledgeSourceUseCase(
        knowledge_repo=SqlAlchemyKnowledgeSourceRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        map_repo=SqlAlchemyStudyMapRepository(db),
    )
    try:
        res = use_case.execute(
            user_id=current_user.id,
            request=CreateKnowledgeSourceRequest(
                node_id=payload.node_id,
                title=payload.title,
                content=payload.content,
                content_type=payload.content_type,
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
    except (EmptyKnowledgeContentError, DomainValidationError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_knowledge_router.post("/knowledge/extract-file", response_model=ExtractedFileResponse)
async def extract_file_text(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
) -> ExtractedFileResponse:
    """Extrai texto localmente de arquivos TXT/MD/PDF/DOCX/CSV sem envio a IAs."""
    _ = current_user
    max_bytes = DocumentTextExtractorService.MAX_FILE_SIZE_BYTES
    raw = await file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Arquivo excede o limite máximo de 15 MB.",
        )

    filename = file.filename or "material.txt"
    c_type = Path(filename).suffix.lstrip(".").upper() or "TEXT"
    try:
        extracted = DocumentTextExtractorService.extract_text(
            raw,
            filename,
            file.content_type,
        )
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return ExtractedFileResponse(
        filename=filename,
        content_type=c_type,
        char_count=len(extracted),
        extracted_text=extracted,
    )


@api_knowledge_router.get(
    "/nodes/{node_id}/knowledge",
    response_model=list[KnowledgeSourceResponse],
)
def get_node_knowledge_sources(
    node_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[KnowledgeSourceResponse]:
    """Lista materiais de conhecimento associados a um Nó."""
    use_case = GetNodeKnowledgeSourcesUseCase(
        knowledge_repo=SqlAlchemyKnowledgeSourceRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        map_repo=SqlAlchemyStudyMapRepository(db),
    )
    try:
        return use_case.execute(user_id=current_user.id, node_id=node_id)
    except (StudyNodeNotFoundError, StudyMapNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@api_knowledge_router.delete("/knowledge/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_knowledge_source(
    source_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Remove material de conhecimento verificando propriedade exclusiva."""
    use_case = DeleteKnowledgeSourceUseCase(knowledge_repo=SqlAlchemyKnowledgeSourceRepository(db))
    try:
        use_case.execute(user_id=current_user.id, source_id=source_id)
        db.commit()
    except KnowledgeSourceNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
