"""Controladores Web SSR/HTMX do Sistema de Flashcards estilo Anki FSRS-4.5."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Query, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyDeckRepository,
    SqlAlchemyFlashcardRepository,
    SqlAlchemyReviewAuditRepository,
)
from src.adapters.storage.media_storage import get_media_storage
from src.adapters.web.templating import get_nav_badges, templates
from src.application.dto.deck_dto import CreateDeckDTO, DeckTreeNodeDTO
from src.application.dto.flashcard_dto import (
    NextDueFlashcardDTO,
    ReviewFlashcardInputDTO,
    UpdateFlashcardDTO,
)
from src.application.ports.media_storage import IMediaStorage
from src.application.use_cases.deck_use_cases import (
    CreateDeckUseCase,
    GetDeckTreeUseCase,
    _compute_full_names,
)
from src.application.use_cases.flashcard_use_cases import (
    GetNextDueFlashcardUseCase,
    ListDeckFlashcardsUseCase,
    ReviewFlashcardUseCase,
    ToggleSuspendFlashcardUseCase,
    UndoLastFlashcardReviewUseCase,
    UpdateFlashcardUseCase,
)
from src.domain.entities import User
from src.domain.exceptions import DomainException
from src.infrastructure.clock import system_clock
from src.infrastructure.database import get_db
from src.infrastructure.security.dependencies import get_current_user

web_flashcard_router = APIRouter(prefix="/flashcards", tags=["Web Flashcards"])


def _flatten_deck_options(nodes: list[DeckTreeNodeDTO]) -> list[DeckTreeNodeDTO]:
    flat: list[DeckTreeNodeDTO] = []
    for node in nodes:
        flat.append(node)
        flat.extend(_flatten_deck_options(node.children))
    return flat


async def _load_study_context(
    db: Session,
    media_storage: IMediaStorage,
    user: User,
    deck_id: UUID,
    feedback_message: str | None = None,
) -> dict[str, object]:
    session_data: NextDueFlashcardDTO = await GetNextDueFlashcardUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        clock_service=system_clock,
        media_storage=media_storage,
    ).execute(user_id=user.id, deck_id=deck_id)
    return {
        "current_user": user,
        "deck_id": deck_id,
        "session_data": session_data,
        "feedback_message": feedback_message,
    }


@web_flashcard_router.get("", response_class=HTMLResponse)
def decks_hub_page(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Renderiza o Hub Hierárquico de Baralhos estilo Anki."""
    deck_tree = GetDeckTreeUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        clock_service=system_clock,
    ).execute(current_user.id)
    badges = get_nav_badges(db, current_user.id)
    totals = {
        "new": sum(d.new_count for d in deck_tree),
        "learning": sum(d.learning_count for d in deck_tree),
        "review": sum(d.review_count for d in deck_tree),
        "total_cards": sum(d.total_cards for d in deck_tree),
    }
    return templates.TemplateResponse(
        request=request,
        name="flashcards/decks_hub.html",
        context={
            "current_user": current_user,
            "deck_tree": deck_tree,
            "flat_decks": _flatten_deck_options(deck_tree),
            "totals": totals,
            "active_tab": "flashcards",
            **badges,
        },
    )


@web_flashcard_router.post("/decks")
def create_deck_web(
    name: Annotated[str, Form(...)],
    parent_id: Annotated[str | None, Form()] = None,
    description: Annotated[str | None, Form()] = None,
    new_cards_per_day: Annotated[int, Form()] = 20,
    max_reviews_per_day: Annotated[int, Form()] = 200,
    desired_retention: Annotated[float, Form()] = 0.90,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """Cria baralho ou sub-baralho via formulário e redireciona ao hub."""
    parsed_parent = UUID(parent_id) if parent_id and parent_id.strip() else None
    try:
        CreateDeckUseCase(deck_repo=SqlAlchemyDeckRepository(db)).execute(
            user_id=current_user.id,
            input_dto=CreateDeckDTO(
                name=name,
                parent_id=parsed_parent,
                description=description,
                new_cards_per_day=new_cards_per_day,
                max_reviews_per_day=max_reviews_per_day,
                desired_retention=desired_retention,
            ),
        )
        db.commit()
    except DomainException:
        db.rollback()
    return RedirectResponse(url="/flashcards", status_code=status.HTTP_303_SEE_OTHER)


@web_flashcard_router.get("/new", response_class=HTMLResponse)
def card_editor_studio_page(
    request: Request,
    deck_id: Annotated[UUID | None, Query()] = None,
    tab: str = Query("single"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Renderiza o Estúdio de Criação e Importação Anki (.apkg / Lote / Multimídia)."""
    deck_tree = GetDeckTreeUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        clock_service=system_clock,
    ).execute(current_user.id)
    badges = get_nav_badges(db, current_user.id)
    return templates.TemplateResponse(
        request=request,
        name="flashcards/card_editor.html",
        context={
            "current_user": current_user,
            "flat_decks": _flatten_deck_options(deck_tree),
            "selected_deck_id": str(deck_id) if deck_id else "",
            "active_studio_tab": tab if tab in ("single", "batch", "apkg") else "single",
            "active_tab": "flashcards",
            **badges,
        },
    )


@web_flashcard_router.get("/decks/{deck_id}/study", response_class=HTMLResponse)
async def study_deck_page(
    request: Request,
    deck_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> Response:
    """Inicia ou continua a sessão de estudo FSRS-4.5 de um Baralho (e seus sub-baralhos)."""
    ctx = await _load_study_context(db, media_storage, current_user, deck_id)
    badges = get_nav_badges(db, current_user.id)
    return templates.TemplateResponse(
        request=request,
        name="flashcards/study_session.html",
        context={**ctx, "active_tab": "flashcards", **badges},
    )


@web_flashcard_router.get("/decks/{deck_id}/study/card", response_class=HTMLResponse)
async def study_deck_card_partial(
    request: Request,
    deck_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> Response:
    """Retorna fragmento HTMX do próximo cartão da fila FSRS."""
    ctx = await _load_study_context(db, media_storage, current_user, deck_id)
    return templates.TemplateResponse(
        request=request,
        name="flashcards/_study_card_partial.html",
        context=ctx,
    )


@web_flashcard_router.post("/decks/{deck_id}/study/review", response_class=HTMLResponse)
async def review_flashcard_web(
    request: Request,
    deck_id: UUID,
    flashcard_id: Annotated[UUID, Form(...)],
    rating: Annotated[int, Form(...)],
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> Response:
    """Submete revisão FSRS-4.5 e devolve o próximo cartão via HTMX sem recarregar."""
    use_case = ReviewFlashcardUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        clock_service=system_clock,
    )
    result = use_case.execute(
        user_id=current_user.id,
        input_dto=ReviewFlashcardInputDTO(flashcard_id=flashcard_id, rating=rating),
    )
    db.commit()
    feedback = f"Agendado para {result.interval_label} ({result.state_after})"
    ctx = await _load_study_context(
        db, media_storage, current_user, deck_id, feedback_message=feedback
    )
    return templates.TemplateResponse(
        request=request,
        name="flashcards/_study_card_partial.html",
        context=ctx,
    )


@web_flashcard_router.post("/decks/{deck_id}/study/undo", response_class=HTMLResponse)
async def undo_flashcard_review_web(
    request: Request,
    deck_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> Response:
    """Desfaz a última revisão do baralho e devolve o cartão restaurado."""
    feedback = "Última revisão desfeita."
    try:
        UndoLastFlashcardReviewUseCase(
            deck_repo=SqlAlchemyDeckRepository(db),
            flashcard_repo=SqlAlchemyFlashcardRepository(db),
            audit_repo=SqlAlchemyReviewAuditRepository(db),
        ).execute(user_id=current_user.id, deck_id=deck_id)
        db.commit()
    except DomainException as exc:
        db.rollback()
        feedback = str(exc)

    ctx = await _load_study_context(
        db, media_storage, current_user, deck_id, feedback_message=feedback
    )
    return templates.TemplateResponse(
        request=request,
        name="flashcards/_study_card_partial.html",
        context=ctx,
    )


@web_flashcard_router.post(
    "/decks/{deck_id}/cards/{flashcard_id}/suspend",
    response_class=HTMLResponse,
)
async def suspend_flashcard_in_session_web(
    request: Request,
    deck_id: UUID,
    flashcard_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> Response:
    """Suspende o cartão atual e avança imediatamente para o próximo."""
    ToggleSuspendFlashcardUseCase(flashcard_repo=SqlAlchemyFlashcardRepository(db)).execute(
        user_id=current_user.id,
        flashcard_id=flashcard_id,
        suspended=True,
    )
    db.commit()
    ctx = await _load_study_context(
        db,
        media_storage,
        current_user,
        deck_id,
        feedback_message="Cartão suspenso no baralho.",
    )
    return templates.TemplateResponse(
        request=request,
        name="flashcards/_study_card_partial.html",
        context=ctx,
    )


@web_flashcard_router.post(
    "/decks/{deck_id}/cards/{flashcard_id}/quick-edit",
    response_class=HTMLResponse,
)
async def quick_edit_flashcard_in_session_web(
    request: Request,
    deck_id: UUID,
    flashcard_id: UUID,
    front_text: Annotated[str, Form()] = "",
    back_text: Annotated[str, Form()] = "",
    tags_raw: Annotated[str, Form()] = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> Response:
    """Edita Frente, Verso e Tags do cartão sem interromper a sessão de estudo."""
    tags = [t.strip() for t in tags_raw.replace(",", " ").split() if t.strip()]
    await UpdateFlashcardUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        clock_service=system_clock,
        media_storage=media_storage,
    ).execute(
        user_id=current_user.id,
        flashcard_id=flashcard_id,
        input_dto=UpdateFlashcardDTO(
            front_text=front_text,
            back_text=back_text,
            tags=tags,
        ),
    )
    db.commit()
    ctx = await _load_study_context(
        db,
        media_storage,
        current_user,
        deck_id,
        feedback_message="Cartão atualizado.",
    )
    return templates.TemplateResponse(
        request=request,
        name="flashcards/_study_card_partial.html",
        context=ctx,
    )


@web_flashcard_router.get("/decks/{deck_id}/cards", response_class=HTMLResponse)
async def cards_browser_page(
    request: Request,
    deck_id: UUID,
    state: str | None = Query(None),
    suspended: str | None = Query(None),
    q: str | None = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> Response:
    """Renderiza o Navegador de Cartões (Card Browser) de um baralho."""
    suspended_filter: bool | None = None
    if suspended == "true":
        suspended_filter = True
    elif suspended == "false":
        suspended_filter = False

    cards = await ListDeckFlashcardsUseCase(
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        media_storage=media_storage,
    ).execute(
        user_id=current_user.id,
        deck_id=deck_id,
        include_subdecks=True,
        state=state or None,
        suspended=suspended_filter,
        query=q or None,
    )

    all_decks = SqlAlchemyDeckRepository(db).list_by_owner(current_user.id)
    full_names = _compute_full_names(all_decks)
    badges = get_nav_badges(db, current_user.id)

    return templates.TemplateResponse(
        request=request,
        name="flashcards/cards_browser.html",
        context={
            "current_user": current_user,
            "deck_id": deck_id,
            "deck_name": full_names.get(deck_id, "Baralho"),
            "cards": cards,
            "filter_state": state or "",
            "filter_suspended": suspended or "",
            "filter_q": q or "",
            "active_tab": "flashcards",
            **badges,
        },
    )
