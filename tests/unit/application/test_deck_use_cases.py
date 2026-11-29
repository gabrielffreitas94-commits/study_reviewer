"""Testes unitários dos casos de uso de Baralhos Hierárquicos e Cotas FSRS."""

from datetime import timedelta
from uuid import uuid4

import pytest

from src.application.dto.deck_dto import CreateDeckDTO, UpdateDeckDTO
from src.application.use_cases.deck_use_cases import (
    CreateDeckUseCase,
    DeleteDeckUseCase,
    GetDeckTreeUseCase,
    UpdateDeckUseCase,
)
from src.domain.entities import Flashcard, MediaItem, ReviewAuditLog
from src.domain.exceptions import (
    CyclicDependencyError,
    DeckNotFoundError,
    DomainValidationError,
    DuplicateEntityError,
    ResourceOwnershipError,
)
from tests.unit.application.fakes import (
    FakeClockService,
    FakeDeckRepository,
    FakeFlashcardRepository,
    FakeMediaStorage,
    FakeReviewAuditRepository,
)


def test_create_hierarchical_deck_and_duplicate_guards() -> None:
    """Cria caminho 'Pai::Filho::Neto', valida pai alheio e impede irmãos duplicados."""
    owner = uuid4()
    other = uuid4()
    deck_repo = FakeDeckRepository()
    uc = CreateDeckUseCase(deck_repo)

    leaf = uc.execute(owner, CreateDeckDTO(name="Idiomas::Japonês::Kanji", new_cards_per_day=15))
    assert leaf.name == "Kanji"
    assert leaf.full_name == "Idiomas::Japonês::Kanji"
    assert leaf.new_cards_per_day == 15

    # Criar outro filho no mesmo pai funciona
    sub2 = uc.execute(owner, CreateDeckDTO(name="Idiomas::Japonês::Gramática"))
    assert sub2.full_name == "Idiomas::Japonês::Gramática"

    # Criar diretamente com parent_id explícito
    parent_jp = next(d for d in deck_repo.list_by_owner(owner) if d.name == "Japonês")
    sub3 = uc.execute(owner, CreateDeckDTO(name="Vocabulário", parent_id=parent_jp.id))
    assert sub3.parent_id == parent_jp.id

    with pytest.raises(DuplicateEntityError):
        uc.execute(owner, CreateDeckDTO(name="Idiomas::Japonês::Kanji"))
    with pytest.raises(DomainValidationError):
        uc.execute(owner, CreateDeckDTO(name=":: ::"))
    with pytest.raises(DeckNotFoundError):
        uc.execute(owner, CreateDeckDTO(name="X", parent_id=uuid4()))
    with pytest.raises(ResourceOwnershipError):
        uc.execute(other, CreateDeckDTO(name="X", parent_id=parent_jp.id))


def test_update_deck_prevents_cycles_and_idor() -> None:
    """Atualiza parâmetros FSRS e impede mover baralho para dentro de seu sub-baralho."""
    owner = uuid4()
    other = uuid4()
    deck_repo = FakeDeckRepository()
    creator = CreateDeckUseCase(deck_repo)
    root = creator.execute(owner, CreateDeckDTO(name="Medicina"))
    child = creator.execute(owner, CreateDeckDTO(name="Cardiologia", parent_id=root.id))
    other_root = creator.execute(owner, CreateDeckDTO(name="Anatomia"))

    uc = UpdateDeckUseCase(deck_repo)
    updated = uc.execute(
        owner,
        child.id,
        UpdateDeckDTO(
            name="Cardio",
            new_cards_per_day=30,
            max_reviews_per_day=150,
            desired_retention=0.92,
            learning_steps="1,5,15",
            relearning_steps="10",
        ),
    )
    assert updated.name == "Cardio"
    assert updated.new_cards_per_day == 30

    # Mover para outro pai e depois de volta à raiz
    moved = uc.execute(owner, child.id, UpdateDeckDTO(parent_id=other_root.id, update_parent=True))
    assert moved.parent_id == other_root.id
    to_root = uc.execute(owner, child.id, UpdateDeckDTO(parent_id=None, update_parent=True))
    assert to_root.parent_id is None

    # Ciclo: tentar colocar 'root' dentro de seu filho (movendo primeiro child para root)
    uc.execute(owner, child.id, UpdateDeckDTO(parent_id=root.id, update_parent=True))
    with pytest.raises(CyclicDependencyError):
        uc.execute(owner, root.id, UpdateDeckDTO(parent_id=child.id, update_parent=True))

    with pytest.raises(DeckNotFoundError):
        uc.execute(owner, uuid4(), UpdateDeckDTO(name="X"))
    with pytest.raises(ResourceOwnershipError):
        uc.execute(other, root.id, UpdateDeckDTO(name="Hack"))
    with pytest.raises(DeckNotFoundError):
        uc.execute(owner, child.id, UpdateDeckDTO(parent_id=uuid4(), update_parent=True))
    other_user_deck = creator.execute(other, CreateDeckDTO(name="Outro"))
    with pytest.raises(ResourceOwnershipError):
        uc.execute(owner, child.id, UpdateDeckDTO(parent_id=other_user_deck.id, update_parent=True))
    with pytest.raises(DuplicateEntityError):
        uc.execute(
            owner, child.id, UpdateDeckDTO(name="Medicina", parent_id=None, update_parent=True)
        )


@pytest.mark.anyio
async def test_delete_deck_and_get_deck_tree_quota_rollup() -> None:
    """Verifica contadores agregados respeitando cotas diárias e remoção de mídias na exclusão."""
    owner = uuid4()
    clock = FakeClockService()
    now = clock.now()
    deck_repo = FakeDeckRepository()
    fc_repo = FakeFlashcardRepository()
    audit_repo = FakeReviewAuditRepository()
    storage = FakeMediaStorage()

    tree_uc = GetDeckTreeUseCase(deck_repo, fc_repo, audit_repo, clock)
    assert tree_uc.execute(owner) == []

    leaf = CreateDeckUseCase(deck_repo).execute(
        owner,
        CreateDeckDTO(name="Direito::Constitucional", new_cards_per_day=1, max_reviews_per_day=1),
    )
    assert leaf.parent_id is not None

    media_item = MediaItem(
        key=f"users/{owner}/image/x.png",
        media_type="image",
        mime_type="image/png",
        filename="x.png",
        size_bytes=10,
    )
    await storage.put_bytes(media_item.key, b"PNGDATA", "image/png")

    # 2 cartões NEW (cota = 1), 1 LEARNING (sem cota), 2 REVIEW vencidos (cota = 1), 1 suspenso
    fc_repo.save_all(
        [
            Flashcard(
                deck_id=leaf.id,
                owner_id=owner,
                front_text="N1",
                back_text="B1",
                front_media=(media_item,),
                state="NEW",
                due_at=now,
            ),
            Flashcard(
                deck_id=leaf.id,
                owner_id=owner,
                front_text="N2",
                back_text="B2",
                state="NEW",
                due_at=now,
            ),
            Flashcard(
                deck_id=leaf.id,
                owner_id=owner,
                front_text="L1",
                back_text="B3",
                state="LEARNING",
                due_at=now - timedelta(minutes=1),
            ),
            Flashcard(
                deck_id=leaf.id,
                owner_id=owner,
                front_text="R1",
                back_text="B4",
                state="REVIEW",
                stability=10.0,
                due_at=now - timedelta(hours=1),
            ),
            Flashcard(
                deck_id=leaf.id,
                owner_id=owner,
                front_text="R2",
                back_text="B5",
                state="REVIEW",
                stability=10.0,
                due_at=now - timedelta(hours=2),
            ),
            Flashcard(
                deck_id=leaf.id,
                owner_id=owner,
                front_text="S1",
                back_text="B6",
                is_suspended=True,
                due_at=now,
            ),
        ]
    )

    tree = tree_uc.execute(owner)
    assert len(tree) == 1
    root_node = tree[0]
    assert root_node.new_count == 1
    assert root_node.learning_count == 1
    assert root_node.review_count == 1
    assert root_node.due_today_count == 3
    assert root_node.total_cards == 6
    assert root_node.suspended_count == 1

    # Registra 1 review NEW e 1 review REVIEW hoje -> esgota cota do dia
    audit_repo.save(
        ReviewAuditLog(
            user_id=owner,
            item_type="FLASHCARD",
            historical_collection_name="Constitucional",
            historical_topic_name="N1",
            review_date=now.date(),
            rating=3,
            state_before="NEW",
            state_after="LEARNING",
            stability_before=0.0,
            stability_after=1.0,
            difficulty_before=0.0,
            difficulty_after=5.0,
            due_before=now,
            due_after=now,
            flashcard_id=uuid4(),
            deck_id=leaf.id,
            logged_at=now,
        )
    )
    audit_repo.save(
        ReviewAuditLog(
            user_id=owner,
            item_type="FLASHCARD",
            historical_collection_name="Constitucional",
            historical_topic_name="R1",
            review_date=now.date(),
            rating=3,
            state_before="REVIEW",
            state_after="REVIEW",
            stability_before=10.0,
            stability_after=20.0,
            difficulty_before=5.0,
            difficulty_after=5.0,
            due_before=now,
            due_after=now,
            flashcard_id=uuid4(),
            deck_id=leaf.id,
            logged_at=now,
        )
    )
    tree_after = tree_uc.execute(owner)
    assert tree_after[0].new_count == 0
    assert tree_after[0].review_count == 0

    del_uc = DeleteDeckUseCase(deck_repo, fc_repo, storage)
    with pytest.raises(DeckNotFoundError):
        await del_uc.execute(owner, uuid4())
    with pytest.raises(ResourceOwnershipError):
        await del_uc.execute(uuid4(), leaf.id)

    await del_uc.execute(owner, root_node.id)
    assert media_item.key not in storage.objects
