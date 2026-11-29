"""Controladores REST para Baralhos Anki, Flashcards FSRS-4.5, Undo e Importação .apkg."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyDeckRepository,
    SqlAlchemyFlashcardRepository,
    SqlAlchemyReviewAuditRepository,
)
from src.adapters.storage.media_storage import get_media_storage
from src.application.dto.deck_dto import CreateDeckDTO, DeckDTO, DeckTreeNodeDTO, UpdateDeckDTO
from src.application.dto.flashcard_dto import (
    ApkgImportResultDTO,
    BatchCreateFlashcardsDTO,
    BatchFlashcardItemDTO,
    CreateFlashcardDTO,
    FlashcardDTO,
    MediaItemInputDTO,
    NextDueFlashcardDTO,
    ReviewFlashcardInputDTO,
    ReviewFlashcardResultDTO,
    UndoFlashcardReviewResultDTO,
    UpdateFlashcardDTO,
)
from src.application.ports.media_storage import MAX_APKG_BYTES, IMediaStorage
from src.application.use_cases.anki_import_use_case import ImportAnkiPackageUseCase
from src.application.use_cases.deck_use_cases import (
    CreateDeckUseCase,
    DeleteDeckUseCase,
    GetDeckTreeUseCase,
    UpdateDeckUseCase,
)
from src.application.use_cases.flashcard_use_cases import (
    BatchCreateFlashcardsUseCase,
    CreateFlashcardUseCase,
    DeleteFlashcardUseCase,
    GetNextDueFlashcardUseCase,
    ListDeckFlashcardsUseCase,
    ReviewFlashcardUseCase,
    ToggleSuspendFlashcardUseCase,
    UndoLastFlashcardReviewUseCase,
    UpdateFlashcardUseCase,
    _to_flashcard_dto,
)
from src.domain.entities import User
from src.domain.exceptions import (
    DeckNotFoundError,
    DomainValidationError,
    DuplicateEntityError,
    FlashcardNotFoundError,
    MediaValidationError,
    NoReviewToUndoError,
    ResourceOwnershipError,
)
from src.infrastructure.clock import system_clock
from src.infrastructure.database import get_db
from src.infrastructure.security.dependencies import get_current_user

api_flashcard_router = APIRouter(prefix="/api/v1", tags=["Decks & Flashcards FSRS"])


class CreateDeckRequest(BaseModel):
    """Payload de criação de baralho ou sub-baralho ('Pai::Filho')."""

    name: str = Field(..., min_length=1, max_length=255)
    parent_id: UUID | None = None
    description: str | None = Field(default=None, max_length=1000)
    new_cards_per_day: int = Field(default=20, ge=0, le=9999)
    max_reviews_per_day: int = Field(default=200, ge=0, le=9999)
    desired_retention: float = Field(default=0.90, ge=0.70, le=0.99)
    learning_steps: str = Field(default="1,10", min_length=1, max_length=60)
    relearning_steps: str = Field(default="10", min_length=1, max_length=60)


class UpdateDeckRequest(BaseModel):
    """Payload parcial para edição de baralho e configurações FSRS."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: UUID | None = None
    update_parent: bool = False
    description: str | None = Field(default=None, max_length=1000)
    new_cards_per_day: int | None = Field(default=None, ge=0, le=9999)
    max_reviews_per_day: int | None = Field(default=None, ge=0, le=9999)
    desired_retention: float | None = Field(default=None, ge=0.70, le=0.99)
    learning_steps: str | None = Field(default=None, min_length=1, max_length=60)
    relearning_steps: str | None = Field(default=None, min_length=1, max_length=60)


class MediaAttachmentSchema(BaseModel):
    """Metadado de mídia vinculada à frente ou verso de um flashcard."""

    key: str = Field(..., min_length=5, max_length=400)
    media_type: str = Field(..., pattern="^(image|audio)$")
    mime_type: str = Field(..., min_length=3, max_length=120)
    filename: str = Field(..., min_length=1, max_length=180)
    size_bytes: int = Field(..., gt=0, le=25 * 1024 * 1024)


class CreateFlashcardRequest(BaseModel):
    """Payload de criação unitária de flashcard multimídia."""

    deck_id: UUID
    front_text: str = Field(default="", max_length=10_000)
    back_text: str = Field(default="", max_length=10_000)
    front_media: list[MediaAttachmentSchema] = Field(default_factory=list)
    back_media: list[MediaAttachmentSchema] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    autoplay_audio: bool = True


class UpdateFlashcardRequest(BaseModel):
    """Payload de atualização de conteúdo/baralho de flashcard."""

    deck_id: UUID | None = None
    front_text: str = Field(default="", max_length=10_000)
    back_text: str = Field(default="", max_length=10_000)
    front_media: list[MediaAttachmentSchema] | None = None
    back_media: list[MediaAttachmentSchema] | None = None
    tags: list[str] | None = None
    autoplay_audio: bool | None = None
    is_suspended: bool | None = None


class BatchFlashcardItemSchema(BaseModel):
    """Item individual de lote."""

    front_text: str = Field(..., min_length=1, max_length=10_000)
    back_text: str = Field(..., min_length=1, max_length=10_000)
    tags: list[str] = Field(default_factory=list)


class BatchCreateFlashcardsRequest(BaseModel):
    """Payload de importação em lote JSON ou CSV/TSV."""

    deck_id: UUID
    items: list[BatchFlashcardItemSchema] = Field(default_factory=list)
    csv_text: str | None = None


class BatchCreateFlashcardsResponse(BaseModel):
    """Resumo da criação em lote."""

    created_count: int
    flashcard_ids: list[UUID]


class SuspendFlashcardRequest(BaseModel):
    """Requisição opcional para suspender ou reativar cartão."""

    suspended: bool | None = None


class ReviewFlashcardRequest(BaseModel):
    """Avaliação Anki FSRS-4.5 nos 4 botões (1=Errei, 2=Difícil, 3=Bom, 4=Fácil)."""

    rating: int = Field(..., ge=1, le=4)


def _deck_tree_to_dict(node: DeckTreeNodeDTO) -> dict[str, Any]:
    return {
        "id": str(node.id),
        "owner_id": str(node.owner_id),
        "parent_id": str(node.parent_id) if node.parent_id else None,
        "name": node.name,
        "full_name": node.full_name,
        "depth": node.depth,
        "description": node.description,
        "new_cards_per_day": node.new_cards_per_day,
        "max_reviews_per_day": node.max_reviews_per_day,
        "desired_retention": node.desired_retention,
        "learning_steps": node.learning_steps,
        "relearning_steps": node.relearning_steps,
        "new_count": node.new_count,
        "learning_count": node.learning_count,
        "review_count": node.review_count,
        "due_today_count": node.due_today_count,
        "total_cards": node.total_cards,
        "suspended_count": node.suspended_count,
        "children": [_deck_tree_to_dict(c) for c in node.children],
    }


def _to_media_input(items: list[MediaAttachmentSchema]) -> list[MediaItemInputDTO]:
    return [
        MediaItemInputDTO(
            key=m.key,
            media_type=m.media_type,
            mime_type=m.mime_type,
            filename=m.filename,
            size_bytes=m.size_bytes,
        )
        for m in items
    ]


@api_flashcard_router.get("/decks/tree")
def get_decks_tree_api(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Retorna árvore hierárquica de baralhos com contadores Anki (Novos, Aprendendo, Revisar)."""
    tree = GetDeckTreeUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        clock_service=system_clock,
    ).execute(current_user.id)
    return [_deck_tree_to_dict(root) for root in tree]


@api_flashcard_router.post(
    "/decks",
    response_model=DeckDTO,
    status_code=status.HTTP_201_CREATED,
)
def create_deck_api(
    payload: CreateDeckRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DeckDTO:
    """Cria novo baralho ou caminho hierárquico ('Pai::Filho')."""
    use_case = CreateDeckUseCase(deck_repo=SqlAlchemyDeckRepository(db))
    try:
        created = use_case.execute(
            user_id=current_user.id,
            input_dto=CreateDeckDTO(
                name=payload.name,
                parent_id=payload.parent_id,
                description=payload.description,
                new_cards_per_day=payload.new_cards_per_day,
                max_reviews_per_day=payload.max_reviews_per_day,
                desired_retention=payload.desired_retention,
                learning_steps=payload.learning_steps,
                relearning_steps=payload.relearning_steps,
            ),
        )
        db.commit()
        return created
    except DeckNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DuplicateEntityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_flashcard_router.patch("/decks/{deck_id}", response_model=DeckDTO)
def update_deck_api(
    deck_id: UUID,
    payload: UpdateDeckRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DeckDTO:
    """Atualiza parâmetros FSRS ou hierarquia do baralho."""
    use_case = UpdateDeckUseCase(deck_repo=SqlAlchemyDeckRepository(db))
    try:
        updated = use_case.execute(
            user_id=current_user.id,
            deck_id=deck_id,
            input_dto=UpdateDeckDTO(
                name=payload.name,
                parent_id=payload.parent_id,
                update_parent=payload.update_parent,
                description=payload.description,
                new_cards_per_day=payload.new_cards_per_day,
                max_reviews_per_day=payload.max_reviews_per_day,
                desired_retention=payload.desired_retention,
                learning_steps=payload.learning_steps,
                relearning_steps=payload.relearning_steps,
            ),
        )
        db.commit()
        return updated
    except DeckNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DuplicateEntityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_flashcard_router.delete("/decks/{deck_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_deck_api(
    deck_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> None:
    """Exclui baralho, sub-baralhos, flashcards e objetos de mídia associados."""
    use_case = DeleteDeckUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        media_storage=media_storage,
    )
    try:
        await use_case.execute(user_id=current_user.id, deck_id=deck_id)
        db.commit()
    except DeckNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@api_flashcard_router.get("/decks/{deck_id}/cards", response_model=list[FlashcardDTO])
async def list_deck_flashcards_api(
    deck_id: UUID,
    include_subdecks: bool = Query(True),
    state: str | None = Query(None),
    suspended: bool | None = Query(None),
    q: str | None = Query(None, max_length=200),
    tag: str | None = Query(None, max_length=60),
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> list[FlashcardDTO]:
    """Navegador de cartões do baralho com filtros FSRS e busca textual."""
    use_case = ListDeckFlashcardsUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        media_storage=media_storage,
    )
    try:
        return await use_case.execute(
            user_id=current_user.id,
            deck_id=deck_id,
            include_subdecks=include_subdecks,
            state=state,
            suspended=suspended,
            query=q,
            tag=tag,
            limit=limit,
            offset=offset,
        )
    except DeckNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@api_flashcard_router.post(
    "/decks/import-apkg",
    response_model=ApkgImportResultDTO,
    status_code=status.HTTP_201_CREATED,
)
async def import_apkg_api(
    file: UploadFile = File(...),
    target_parent_deck_id: Annotated[UUID | None, Form()] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> ApkgImportResultDTO:
    """Importa pacote Anki (.apkg) extraindo baralhos, notas e mídias com segurança."""
    filename = (file.filename or "").strip()
    if not filename.lower().endswith(".apkg"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Apenas arquivos com extensão .apkg são aceitos.",
        )
    raw = await file.read(MAX_APKG_BYTES + 1)
    use_case = ImportAnkiPackageUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        media_storage=media_storage,
        clock_service=system_clock,
    )
    try:
        result = await use_case.execute(
            user_id=current_user.id,
            filename=filename,
            data=raw,
            target_parent_deck_id=target_parent_deck_id,
        )
        db.commit()
        return result
    except DeckNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except MediaValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_flashcard_router.post(
    "/flashcards",
    response_model=FlashcardDTO,
    status_code=status.HTTP_201_CREATED,
)
async def create_flashcard_api(
    payload: CreateFlashcardRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> FlashcardDTO:
    """Cria um flashcard individual com suporte a Markdown, imagens e áudio."""
    use_case = CreateFlashcardUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        clock_service=system_clock,
        media_storage=media_storage,
    )
    try:
        created = await use_case.execute(
            user_id=current_user.id,
            input_dto=CreateFlashcardDTO(
                deck_id=payload.deck_id,
                front_text=payload.front_text,
                back_text=payload.back_text,
                front_media=_to_media_input(payload.front_media),
                back_media=_to_media_input(payload.back_media),
                tags=payload.tags,
                autoplay_audio=payload.autoplay_audio,
            ),
        )
        db.commit()
        return created
    except DeckNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_flashcard_router.post(
    "/flashcards/batch",
    response_model=BatchCreateFlashcardsResponse,
    status_code=status.HTTP_201_CREATED,
)
def batch_create_flashcards_api(
    payload: BatchCreateFlashcardsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BatchCreateFlashcardsResponse:
    """Importa vários cartões via tabela JSON ou texto CSV/TSV."""
    use_case = BatchCreateFlashcardsUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        clock_service=system_clock,
    )
    try:
        ids = use_case.execute(
            user_id=current_user.id,
            input_dto=BatchCreateFlashcardsDTO(
                deck_id=payload.deck_id,
                items=[
                    BatchFlashcardItemDTO(
                        front_text=item.front_text,
                        back_text=item.back_text,
                        tags=item.tags,
                    )
                    for item in payload.items
                ],
                csv_text=payload.csv_text,
            ),
        )
        db.commit()
        return BatchCreateFlashcardsResponse(created_count=len(ids), flashcard_ids=ids)
    except DeckNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_flashcard_router.get("/flashcards/{flashcard_id}", response_model=FlashcardDTO)
async def get_flashcard_api(
    flashcard_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> FlashcardDTO:
    """Obtém detalhes de um flashcard verificando propriedade."""
    card = SqlAlchemyFlashcardRepository(db).get_by_id(flashcard_id)
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Flashcard não encontrado."
        )
    if card.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sem permissão para acessar este flashcard.",
        )
    deck = SqlAlchemyDeckRepository(db).get_by_id(card.deck_id)
    return await _to_flashcard_dto(card, deck.name if deck else "", media_storage)


@api_flashcard_router.patch("/flashcards/{flashcard_id}", response_model=FlashcardDTO)
async def update_flashcard_api(
    flashcard_id: UUID,
    payload: UpdateFlashcardRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> FlashcardDTO:
    """Atualiza texto, mídias, tags ou suspensão do flashcard."""
    use_case = UpdateFlashcardUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        clock_service=system_clock,
        media_storage=media_storage,
    )
    try:
        updated = await use_case.execute(
            user_id=current_user.id,
            flashcard_id=flashcard_id,
            input_dto=UpdateFlashcardDTO(
                deck_id=payload.deck_id,
                front_text=payload.front_text,
                back_text=payload.back_text,
                front_media=(
                    _to_media_input(payload.front_media)
                    if payload.front_media is not None
                    else None
                ),
                back_media=(
                    _to_media_input(payload.back_media) if payload.back_media is not None else None
                ),
                tags=payload.tags,
                autoplay_audio=payload.autoplay_audio,
                is_suspended=payload.is_suspended,
            ),
        )
        db.commit()
        return updated
    except (FlashcardNotFoundError, DeckNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_flashcard_router.post("/flashcards/{flashcard_id}/suspend")
def toggle_suspend_flashcard_api(
    flashcard_id: UUID,
    payload: SuspendFlashcardRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Suspende ou reativa um flashcard sem zerar estabilidade FSRS."""
    use_case = ToggleSuspendFlashcardUseCase(flashcard_repo=SqlAlchemyFlashcardRepository(db))
    try:
        card = use_case.execute(
            user_id=current_user.id,
            flashcard_id=flashcard_id,
            suspended=payload.suspended if payload is not None else None,
        )
        db.commit()
        return {"id": str(card.id), "is_suspended": card.is_suspended}
    except FlashcardNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@api_flashcard_router.delete("/flashcards/{flashcard_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_flashcard_api(
    flashcard_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> None:
    """Exclui flashcard definitivamente e remove suas mídias no storage."""
    use_case = DeleteFlashcardUseCase(
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        media_storage=media_storage,
    )
    try:
        await use_case.execute(user_id=current_user.id, flashcard_id=flashcard_id)
        db.commit()
    except FlashcardNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@api_flashcard_router.get("/decks/{deck_id}/study/next", response_model=NextDueFlashcardDTO)
async def get_next_due_flashcard_api(
    deck_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> NextDueFlashcardDTO:
    """Retorna próximo flashcard da fila FSRS com previsões nos 4 botões Anki."""
    use_case = GetNextDueFlashcardUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        clock_service=system_clock,
        media_storage=media_storage,
    )
    try:
        return await use_case.execute(user_id=current_user.id, deck_id=deck_id)
    except DeckNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@api_flashcard_router.post(
    "/flashcards/{flashcard_id}/review",
    response_model=ReviewFlashcardResultDTO,
)
def review_flashcard_api(
    flashcard_id: UUID,
    payload: ReviewFlashcardRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewFlashcardResultDTO:
    """Processa revisão FSRS-4.5 (1=Errei, 2=Difícil, 3=Bom, 4=Fácil)."""
    use_case = ReviewFlashcardUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        clock_service=system_clock,
    )
    try:
        res = use_case.execute(
            user_id=current_user.id,
            input_dto=ReviewFlashcardInputDTO(flashcard_id=flashcard_id, rating=payload.rating),
        )
        db.commit()
        return res
    except (FlashcardNotFoundError, DeckNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@api_flashcard_router.post("/flashcards/undo", response_model=UndoFlashcardReviewResultDTO)
def undo_last_flashcard_review_api(
    deck_id: Annotated[UUID | None, Query()] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UndoFlashcardReviewResultDTO:
    """Desfaz a última revisão de flashcard restaurando o estado FSRS anterior."""
    use_case = UndoLastFlashcardReviewUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
    )
    try:
        res = use_case.execute(user_id=current_user.id, deck_id=deck_id)
        db.commit()
        return res
    except (DeckNotFoundError, FlashcardNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NoReviewToUndoError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
