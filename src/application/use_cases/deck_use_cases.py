"""Casos de uso de Baralhos Hierárquicos e Sub-baralhos Anki FSRS."""

from datetime import UTC, date, datetime
from uuid import UUID

from src.application.dto.deck_dto import (
    CreateDeckDTO,
    DeckDTO,
    DeckTreeNodeDTO,
    UpdateDeckDTO,
)
from src.application.ports.media_storage import IMediaStorage
from src.application.ports.repositories import (
    IClockService,
    IDeckRepository,
    IFlashcardRepository,
    IReviewAuditRepository,
)
from src.domain.entities import Deck
from src.domain.exceptions import (
    CyclicDependencyError,
    DeckNotFoundError,
    DomainValidationError,
    DuplicateEntityError,
    ResourceOwnershipError,
)


def _compute_full_names(decks: list[Deck]) -> dict[UUID, str]:
    by_id = {d.id: d for d in decks}
    memo: dict[UUID, str] = {}

    def _resolve(deck_id: UUID, visited: set[UUID]) -> str:
        if deck_id in memo:
            return memo[deck_id]
        deck = by_id[deck_id]
        if deck.parent_id is None or deck.parent_id not in by_id or deck.parent_id in visited:
            memo[deck_id] = deck.name
            return deck.name
        visited.add(deck_id)
        parent_name = _resolve(deck.parent_id, visited)
        full = f"{parent_name}::{deck.name}"
        memo[deck_id] = full
        return full

    for d in decks:
        _resolve(d.id, set())
    return memo


def ensure_deck_path(
    deck_repo: IDeckRepository,
    owner_id: UUID,
    deck_path: str,
    root_parent_id: UUID | None = None,
) -> tuple[Deck, bool]:
    """Localiza ou cria cadeia de baralhos separados por '::' (idempotente).

    Returns:
        Tupla ``(baralho_folha, criou_ao_menos_um)``.
    """
    segments = [seg.strip() for seg in (deck_path or "").split("::") if seg.strip()]
    if not segments:
        raise DomainValidationError("Nome do baralho não pode ser vazio.")

    existing = deck_repo.list_by_owner(owner_id)
    by_parent_name: dict[tuple[UUID | None, str], Deck] = {
        (d.parent_id, d.name.lower()): d for d in existing
    }

    current_parent_id = root_parent_id
    created_any = False
    leaf: Deck | None = None

    for seg in segments:
        key = (current_parent_id, seg.lower())
        found = by_parent_name.get(key)
        if found is None:
            found = deck_repo.save(Deck(owner_id=owner_id, name=seg, parent_id=current_parent_id))
            by_parent_name[key] = found
            created_any = True
        current_parent_id = found.id
        leaf = found

    if leaf is None:  # pragma: no cover
        raise DomainValidationError("Caminho de baralho inválido.")
    return leaf, created_any


class CreateDeckUseCase:
    """Cria um novo baralho ou caminho hierárquico estilo 'Pai::Filho'."""

    def __init__(self, deck_repo: IDeckRepository) -> None:
        self._deck_repo = deck_repo

    def execute(self, user_id: UUID, input_dto: CreateDeckDTO) -> DeckDTO:
        """Valida pai, previne duplicata no nó folha e persiste baralho com config FSRS."""
        if input_dto.parent_id is not None:
            parent = self._deck_repo.get_by_id(input_dto.parent_id)
            if parent is None:
                raise DeckNotFoundError("Baralho pai não encontrado.")
            if parent.owner_id != user_id:
                raise ResourceOwnershipError(
                    "Você não tem permissão para criar sub-baralhos neste baralho."
                )

        segments = [seg.strip() for seg in (input_dto.name or "").split("::") if seg.strip()]
        if not segments:
            raise DomainValidationError("Nome do baralho deve conter entre 1 e 120 caracteres.")

        current_parent_id = input_dto.parent_id
        if len(segments) > 1:
            parent_path = "::".join(segments[:-1])
            parent_deck, _ = ensure_deck_path(
                deck_repo=self._deck_repo,
                owner_id=user_id,
                deck_path=parent_path,
                root_parent_id=input_dto.parent_id,
            )
            current_parent_id = parent_deck.id

        leaf_name = segments[-1]
        if self._deck_repo.exists_sibling_by_name(user_id, current_parent_id, leaf_name):
            raise DuplicateEntityError(
                f"Já existe um baralho chamado '{leaf_name}' neste nível hierárquico."
            )

        deck = self._deck_repo.save(
            Deck(
                owner_id=user_id,
                name=leaf_name,
                parent_id=current_parent_id,
                description=input_dto.description,
                new_cards_per_day=input_dto.new_cards_per_day,
                max_reviews_per_day=input_dto.max_reviews_per_day,
                desired_retention=input_dto.desired_retention,
                learning_steps=input_dto.learning_steps,
                relearning_steps=input_dto.relearning_steps,
            )
        )
        all_decks = self._deck_repo.list_by_owner(user_id)
        full_names = _compute_full_names(all_decks)
        return DeckDTO(
            id=deck.id,
            owner_id=deck.owner_id,
            parent_id=deck.parent_id,
            name=deck.name,
            full_name=full_names.get(deck.id, deck.name),
            description=deck.description,
            new_cards_per_day=deck.new_cards_per_day,
            max_reviews_per_day=deck.max_reviews_per_day,
            desired_retention=deck.desired_retention,
            learning_steps=deck.learning_steps,
            relearning_steps=deck.relearning_steps,
            created_at=deck.created_at,
            updated_at=deck.updated_at,
        )


class UpdateDeckUseCase:
    """Atualiza nome, hierarquia e parâmetros FSRS de um baralho."""

    def __init__(self, deck_repo: IDeckRepository) -> None:
        self._deck_repo = deck_repo

    def execute(self, user_id: UUID, deck_id: UUID, input_dto: UpdateDeckDTO) -> DeckDTO:
        """Valida propriedade, evita ciclos na árvore e salva configurações."""
        deck = self._deck_repo.get_by_id(deck_id)
        if deck is None:
            raise DeckNotFoundError("Baralho não encontrado.")
        if deck.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para editar este baralho.")

        new_parent_id = input_dto.parent_id if input_dto.update_parent else deck.parent_id
        if new_parent_id != deck.parent_id and new_parent_id is not None:
            target_parent = self._deck_repo.get_by_id(new_parent_id)
            if target_parent is None:
                raise DeckNotFoundError("Baralho pai de destino não encontrado.")
            if target_parent.owner_id != user_id:
                raise ResourceOwnershipError("Sem permissão para mover para este baralho pai.")
            descendants = set(self._deck_repo.get_descendant_ids(user_id, deck_id))
            if new_parent_id in descendants:
                raise CyclicDependencyError(
                    "Um baralho não pode ser movido para si mesmo ou seus sub-baralhos."
                )

        new_name = input_dto.name.strip() if input_dto.name is not None else deck.name
        if new_name.lower() != deck.name.lower() or new_parent_id != deck.parent_id:
            if self._deck_repo.exists_sibling_by_name(
                user_id, new_parent_id, new_name, exclude_id=deck_id
            ):
                raise DuplicateEntityError(
                    f"Já existe um baralho chamado '{new_name}' no nível de destino."
                )

        updated = Deck(
            id=deck.id,
            owner_id=deck.owner_id,
            name=new_name,
            parent_id=new_parent_id,
            description=(
                input_dto.description if input_dto.description is not None else deck.description
            ),
            new_cards_per_day=(
                input_dto.new_cards_per_day
                if input_dto.new_cards_per_day is not None
                else deck.new_cards_per_day
            ),
            max_reviews_per_day=(
                input_dto.max_reviews_per_day
                if input_dto.max_reviews_per_day is not None
                else deck.max_reviews_per_day
            ),
            desired_retention=(
                input_dto.desired_retention
                if input_dto.desired_retention is not None
                else deck.desired_retention
            ),
            learning_steps=(
                input_dto.learning_steps
                if input_dto.learning_steps is not None
                else deck.learning_steps
            ),
            relearning_steps=(
                input_dto.relearning_steps
                if input_dto.relearning_steps is not None
                else deck.relearning_steps
            ),
            created_at=deck.created_at,
            updated_at=datetime.now(UTC),
        )
        saved = self._deck_repo.save(updated)
        all_decks = self._deck_repo.list_by_owner(user_id)
        full_names = _compute_full_names(all_decks)
        return DeckDTO(
            id=saved.id,
            owner_id=saved.owner_id,
            parent_id=saved.parent_id,
            name=saved.name,
            full_name=full_names.get(saved.id, saved.name),
            description=saved.description,
            new_cards_per_day=saved.new_cards_per_day,
            max_reviews_per_day=saved.max_reviews_per_day,
            desired_retention=saved.desired_retention,
            learning_steps=saved.learning_steps,
            relearning_steps=saved.relearning_steps,
            created_at=saved.created_at,
            updated_at=saved.updated_at,
        )


class DeleteDeckUseCase:
    """Exclui um baralho, seus sub-baralhos, flashcards e mídias associadas."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository | None = None,
        media_storage: IMediaStorage | None = None,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._media_storage = media_storage

    async def execute(self, user_id: UUID, deck_id: UUID) -> None:
        """Valida posse e remove o baralho em cascata, limpando objetos de mídia."""
        deck = self._deck_repo.get_by_id(deck_id)
        if deck is None:
            raise DeckNotFoundError("Baralho não encontrado.")
        if deck.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para excluir este baralho.")

        media_keys: list[str] = []
        if self._flashcard_repo is not None and self._media_storage is not None:
            descendant_ids = self._deck_repo.get_descendant_ids(user_id, deck_id)
            cards = self._flashcard_repo.list_by_deck_ids(
                owner_id=user_id,
                deck_ids=descendant_ids,
                limit=10_000,
            )
            for card in cards:
                media_keys.extend(item.key for item in card.front_media)
                media_keys.extend(item.key for item in card.back_media)

        self._deck_repo.delete(deck_id)

        if self._media_storage is not None:
            for key in set(media_keys):
                await self._media_storage.delete_object(key)


class GetDeckTreeUseCase:
    """Constrói árvore hierárquica de baralhos com contadores Anki roll-up respeitando cotas."""

    def __init__(
        self,
        deck_repo: IDeckRepository,
        flashcard_repo: IFlashcardRepository,
        audit_repo: IReviewAuditRepository,
        clock_service: IClockService | None = None,
    ) -> None:
        self._deck_repo = deck_repo
        self._flashcard_repo = flashcard_repo
        self._audit_repo = audit_repo
        self._clock = clock_service

    def execute(self, user_id: UUID) -> list[DeckTreeNodeDTO]:
        """Retorna lista de baralhos raiz aninhando sub-baralhos e somando contadores."""
        decks = self._deck_repo.list_by_owner(user_id)
        if not decks:
            return []

        now = self._clock.now() if self._clock is not None else datetime.now(UTC)
        today: date = now.date()

        raw_stats = self._flashcard_repo.count_stats_by_deck(user_id, now)
        today_reviews = self._audit_repo.count_today_flashcard_reviews_by_deck(user_id, today)
        full_names = _compute_full_names(decks)

        children_by_parent: dict[UUID | None, list[Deck]] = {}
        for deck in decks:
            parent_key = deck.parent_id if any(d.id == deck.parent_id for d in decks) else None
            children_by_parent.setdefault(parent_key, []).append(deck)

        def _build_node(deck: Deck, depth: int) -> DeckTreeNodeDTO:
            child_nodes = [
                _build_node(child, depth + 1)
                for child in sorted(
                    children_by_parent.get(deck.id, []),
                    key=lambda item: item.name.lower(),
                )
            ]

            bucket = raw_stats.get(
                deck.id,
                {"new": 0, "learning": 0, "review": 0, "total": 0, "suspended": 0},
            )
            studied_new, studied_rev = today_reviews.get(deck.id, (0, 0))
            rem_new = max(0, deck.new_cards_per_day - studied_new)
            rem_rev = max(0, deck.max_reviews_per_day - studied_rev)

            direct_new = min(bucket["new"], rem_new)
            direct_learning = bucket["learning"]
            direct_review = min(bucket["review"], rem_rev)

            new_count = direct_new + sum(c.new_count for c in child_nodes)
            learning_count = direct_learning + sum(c.learning_count for c in child_nodes)
            review_count = direct_review + sum(c.review_count for c in child_nodes)
            total_cards = bucket["total"] + sum(c.total_cards for c in child_nodes)
            suspended_count = bucket["suspended"] + sum(c.suspended_count for c in child_nodes)

            return DeckTreeNodeDTO(
                id=deck.id,
                owner_id=deck.owner_id,
                parent_id=deck.parent_id,
                name=deck.name,
                full_name=full_names.get(deck.id, deck.name),
                depth=depth,
                description=deck.description,
                new_cards_per_day=deck.new_cards_per_day,
                max_reviews_per_day=deck.max_reviews_per_day,
                desired_retention=deck.desired_retention,
                learning_steps=deck.learning_steps,
                relearning_steps=deck.relearning_steps,
                new_count=new_count,
                learning_count=learning_count,
                review_count=review_count,
                due_today_count=new_count + learning_count + review_count,
                total_cards=total_cards,
                suspended_count=suspended_count,
                children=child_nodes,
            )

        roots = sorted(children_by_parent.get(None, []), key=lambda item: item.name.lower())
        return [_build_node(root, 0) for root in roots]
