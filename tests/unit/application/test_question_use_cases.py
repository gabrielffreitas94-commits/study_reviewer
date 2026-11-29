"""Testes unitários dos casos de uso de Perguntas Abertas com motor FSRS-4.5."""

from datetime import timedelta
from uuid import uuid4

import pytest

from src.application.dto.question_dto import (
    CreateQuestionDTO,
    ReviewQuestionInputDTO,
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
from src.domain.entities import StudyMap, StudyNode
from src.domain.exceptions import (
    QuestionNotDueError,
    QuestionNotFoundError,
    ResourceOwnershipError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)
from src.domain.fsrs import RATING_AGAIN, RATING_EASY
from tests.unit.application.fakes import (
    FakeClockService,
    FakeQuestionProgressRepository,
    FakeQuestionRepository,
    FakeReviewAuditRepository,
    FakeStudyMapRepository,
    FakeStudyNodeRepository,
)


def test_question_crud_fsrs_due_queue_and_anti_exploit() -> None:
    """Valida criação, edição, fila FSRS-4.5, promoção, bloqueio antecipado e exclusão."""
    owner = uuid4()
    other = uuid4()
    clock = FakeClockService()
    map_repo = FakeStudyMapRepository()
    node_repo = FakeStudyNodeRepository()
    q_repo = FakeQuestionRepository()
    prog_repo = FakeQuestionProgressRepository(q_repo, node_repo, map_repo)
    audit_repo = FakeReviewAuditRepository()

    smap = map_repo.save(StudyMap(owner_id=owner, title="Compiladores"))
    node = node_repo.save(StudyNode(map_id=smap.id, title="Análise Léxica"))

    create_uc = CreateQuestionUseCase(q_repo, prog_repo, node_repo, map_repo, clock)
    created = create_uc.execute(
        owner,
        CreateQuestionDTO(
            node_id=node.id, prompt="O que é um Autômato?", expected_answer="Máquina de estados."
        ),
    )
    assert created.node_id == node.id

    with pytest.raises(StudyNodeNotFoundError):
        create_uc.execute(
            owner, CreateQuestionDTO(node_id=uuid4(), prompt="A", expected_answer="B")
        )
    with pytest.raises(ResourceOwnershipError):
        create_uc.execute(
            other, CreateQuestionDTO(node_id=node.id, prompt="A", expected_answer="B")
        )

    orphan_node = node_repo.save(StudyNode(map_id=uuid4(), title="Órfão"))
    with pytest.raises(StudyMapNotFoundError):
        create_uc.execute(
            owner, CreateQuestionDTO(node_id=orphan_node.id, prompt="A", expected_answer="B")
        )

    list_uc = ListQuestionsByNodeUseCase(q_repo, node_repo, map_repo)
    assert len(list_uc.execute(owner, node.id)) == 1
    with pytest.raises(StudyNodeNotFoundError):
        list_uc.execute(owner, uuid4())
    with pytest.raises(StudyMapNotFoundError):
        list_uc.execute(owner, orphan_node.id)
    with pytest.raises(ResourceOwnershipError):
        list_uc.execute(other, node.id)

    get_uc = GetQuestionByIdUseCase(q_repo, node_repo, map_repo)
    assert get_uc.execute(owner, created.id).id == created.id
    with pytest.raises(QuestionNotFoundError):
        get_uc.execute(owner, uuid4())
    with pytest.raises(ResourceOwnershipError):
        get_uc.execute(other, created.id)

    upd_uc = UpdateQuestionUseCase(q_repo)
    updated = upd_uc.execute(
        owner,
        UpdateQuestionDTO(
            question_id=created.id, prompt="AFD vs AFN?", expected_answer="Determinismo."
        ),
    )
    assert updated.prompt == "AFD vs AFN?"
    with pytest.raises(QuestionNotFoundError):
        upd_uc.execute(
            owner, UpdateQuestionDTO(question_id=uuid4(), prompt="X", expected_answer="Y")
        )
    with pytest.raises(ResourceOwnershipError):
        upd_uc.execute(
            other, UpdateQuestionDTO(question_id=created.id, prompt="X", expected_answer="Y")
        )

    due = GetDueQuestionsUseCase(prog_repo, clock).execute(owner, map_id=smap.id, node_id=node.id)
    assert len(due) == 1

    review_uc = ReviewQuestionUseCase(q_repo, prog_repo, audit_repo, node_repo, map_repo, clock)
    res_easy = review_uc.execute(
        owner,
        ReviewQuestionInputDTO(
            question_id=created.id,
            rating=RATING_EASY,
            student_answer="AFD não possui transições épsilon",
            evaluation_mode="WRITTEN_SELF_REVIEW",
        ),
    )
    assert res_easy.new_state == "REVIEW"
    assert res_easy.is_promoted is True

    # Anti-exploit: revisar imediatamente após graduação futura deve falhar
    with pytest.raises(QuestionNotDueError):
        review_uc.execute(
            owner, ReviewQuestionInputDTO(question_id=created.id, rating=RATING_AGAIN)
        )

    # Usuário sem progresso prévio num mapa público cria progresso on-the-fly
    public_map = map_repo.save(StudyMap(owner_id=owner, title="Pública", is_public=True))
    pub_node = node_repo.save(StudyNode(map_id=public_map.id, title="Nó Público"))
    pub_q = create_uc.execute(
        owner, CreateQuestionDTO(node_id=pub_node.id, prompt="P?", expected_answer="R.")
    )
    clock.set_now(clock.now() + timedelta(minutes=1))
    res_pub = review_uc.execute(
        other, ReviewQuestionInputDTO(question_id=pub_q.id, rating=RATING_EASY)
    )
    assert res_pub.new_state == "REVIEW"

    with pytest.raises(QuestionNotFoundError):
        review_uc.execute(owner, ReviewQuestionInputDTO(question_id=uuid4(), rating=RATING_EASY))
    with pytest.raises(ResourceOwnershipError):
        review_uc.execute(
            other, ReviewQuestionInputDTO(question_id=created.id, rating=RATING_AGAIN)
        )

    del_uc = DeleteQuestionUseCase(q_repo)
    with pytest.raises(ResourceOwnershipError):
        del_uc.execute(other, created.id)
    del_uc.execute(owner, created.id)
    with pytest.raises(QuestionNotFoundError):
        del_uc.execute(owner, created.id)
