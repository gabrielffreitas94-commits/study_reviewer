"""Casos de uso de Perguntas Abertas com motor Anki FSRS-4.5 (Clean Architecture - Camada 2)."""

from datetime import timedelta
from uuid import UUID

from src.application.dto.question_dto import (
    CreateQuestionDTO,
    DueQuestionItemDTO,
    QuestionDTO,
    ReviewQuestionInputDTO,
    ReviewQuestionResultDTO,
    UpdateQuestionDTO,
)
from src.application.ports.repositories import (
    IClockService,
    IQuestionProgressRepository,
    IQuestionRepository,
    IReviewAuditRepository,
    IStudyMapRepository,
    IStudyNodeRepository,
)
from src.domain.entities import Question, ReviewAuditLog, UserQuestionProgress
from src.domain.exceptions import (
    QuestionNotDueError,
    QuestionNotFoundError,
    ResourceOwnershipError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)
from src.domain.fsrs import FSRSConfig, FSRSSchedulerService

_LEARN_AHEAD_WINDOW = timedelta(minutes=20)


def _to_question_dto(question: Question) -> QuestionDTO:
    return QuestionDTO(
        id=question.id,
        node_id=question.node_id,
        prompt=question.prompt,
        expected_answer=question.expected_answer,
        created_at=question.created_at,
    )


class CreateQuestionUseCase:
    """Cria uma Pergunta Aberta vinculada a um Nó e inicializa seu progresso FSRS."""

    def __init__(
        self,
        question_repo: IQuestionRepository,
        progress_repo: IQuestionProgressRepository,
        node_repo: IStudyNodeRepository,
        map_repo: IStudyMapRepository,
        clock_service: IClockService,
    ) -> None:
        self._question_repo = question_repo
        self._progress_repo = progress_repo
        self._node_repo = node_repo
        self._map_repo = map_repo
        self._clock = clock_service

    def execute(self, user_id: UUID, input_dto: CreateQuestionDTO) -> QuestionDTO:
        """Cria pergunta após validar posse do nó/mapa e inicializa estado NEW no FSRS."""
        node = self._node_repo.get_by_id(input_dto.node_id)
        if node is None:
            raise StudyNodeNotFoundError(f"Nó '{input_dto.node_id}' não encontrado.")

        study_map = self._map_repo.get_by_id(node.map_id)
        if study_map is None:
            raise StudyMapNotFoundError("Mapa de estudos não encontrado.")
        if study_map.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para criar perguntas neste nó.")

        now = self._clock.now()
        question = Question(
            owner_id=user_id,
            node_id=node.id,
            prompt=input_dto.prompt,
            expected_answer=input_dto.expected_answer,
            created_at=now.date(),
        )
        self._question_repo.save(question)

        progress = UserQuestionProgress(
            user_id=user_id,
            question_id=question.id,
            state="NEW",
            due_at=now,
        )
        self._progress_repo.save(progress)
        return _to_question_dto(question)


class ListQuestionsByNodeUseCase:
    """Lista todas as perguntas associadas a um Nó da Árvore."""

    def __init__(
        self,
        question_repo: IQuestionRepository,
        node_repo: IStudyNodeRepository,
        map_repo: IStudyMapRepository,
    ) -> None:
        self._question_repo = question_repo
        self._node_repo = node_repo
        self._map_repo = map_repo

    def execute(self, user_id: UUID, node_id: UUID) -> list[QuestionDTO]:
        """Retorna perguntas do nó caso o usuário seja dono ou o mapa seja público."""
        node = self._node_repo.get_by_id(node_id)
        if node is None:
            raise StudyNodeNotFoundError(f"Nó '{node_id}' não encontrado.")

        study_map = self._map_repo.get_by_id(node.map_id)
        if study_map is None:
            raise StudyMapNotFoundError("Mapa de estudos não encontrado.")
        if not study_map.is_public and study_map.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para listar perguntas deste nó.")

        questions = self._question_repo.list_by_node(node_id)
        return [_to_question_dto(q) for q in questions]


class GetQuestionByIdUseCase:
    """Busca uma Pergunta Aberta garantindo autorização de leitura."""

    def __init__(
        self,
        question_repo: IQuestionRepository,
        node_repo: IStudyNodeRepository,
        map_repo: IStudyMapRepository,
    ) -> None:
        self._question_repo = question_repo
        self._node_repo = node_repo
        self._map_repo = map_repo

    def execute(self, user_id: UUID, question_id: UUID) -> QuestionDTO:
        """Retorna a pergunta se pertencer ao usuário ou a um mapa público."""
        question = self._question_repo.get_by_id(question_id)
        if question is None:
            raise QuestionNotFoundError("Pergunta não encontrada.")

        node = self._node_repo.get_by_id(question.node_id)
        study_map = self._map_repo.get_by_id(node.map_id) if node is not None else None
        can_read = question.owner_id == user_id or (study_map is not None and study_map.is_public)
        if not can_read:
            raise ResourceOwnershipError("Sem permissão para visualizar esta pergunta.")

        return _to_question_dto(question)


class UpdateQuestionUseCase:
    """Atualiza enunciado e gabarito de uma Pergunta Aberta do usuário."""

    def __init__(self, question_repo: IQuestionRepository) -> None:
        self._question_repo = question_repo

    def execute(self, user_id: UUID, input_dto: UpdateQuestionDTO) -> QuestionDTO:
        """Valida propriedade exclusiva e salva o conteúdo atualizado."""
        existing = self._question_repo.get_by_id(input_dto.question_id)
        if existing is None:
            raise QuestionNotFoundError("Pergunta não encontrada.")
        if existing.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para editar esta pergunta.")

        updated = Question(
            id=existing.id,
            owner_id=existing.owner_id,
            node_id=existing.node_id,
            prompt=input_dto.prompt,
            expected_answer=input_dto.expected_answer,
            created_at=existing.created_at,
        )
        self._question_repo.save(updated)
        return _to_question_dto(updated)


class DeleteQuestionUseCase:
    """Exclui uma Pergunta Aberta pertencente ao estudante."""

    def __init__(self, question_repo: IQuestionRepository) -> None:
        self._question_repo = question_repo

    def execute(self, user_id: UUID, question_id: UUID) -> None:
        """Garante posse e remove a pergunta (logs históricos preservam snapshot)."""
        existing = self._question_repo.get_by_id(question_id)
        if existing is None:
            raise QuestionNotFoundError("Pergunta não encontrada.")
        if existing.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para excluir esta pergunta.")
        self._question_repo.delete(question_id)


class GetDueQuestionsUseCase:
    """Obtém a fila de Perguntas Abertas pendentes de revisão FSRS."""

    def __init__(
        self,
        progress_repo: IQuestionProgressRepository,
        clock_service: IClockService,
    ) -> None:
        self._progress_repo = progress_repo
        self._clock = clock_service

    def execute(
        self,
        user_id: UUID,
        map_id: UUID | None = None,
        node_id: UUID | None = None,
        limit: int = 50,
    ) -> list[DueQuestionItemDTO]:
        """Retorna fila ordenada por prioridade Anki com learn-ahead de 20 minutos."""
        now = self._clock.now()
        learn_ahead_cutoff = now + _LEARN_AHEAD_WINDOW
        return self._progress_repo.get_due_questions(
            user_id=user_id,
            now=now,
            learn_ahead_cutoff=learn_ahead_cutoff,
            map_id=map_id,
            node_id=node_id,
            limit=limit,
        )


class ReviewQuestionUseCase:
    """Processa revisão manual FSRS-4.5 de uma Pergunta Aberta e grava auditoria."""

    def __init__(
        self,
        question_repo: IQuestionRepository,
        progress_repo: IQuestionProgressRepository,
        audit_repo: IReviewAuditRepository,
        node_repo: IStudyNodeRepository,
        map_repo: IStudyMapRepository,
        clock_service: IClockService,
    ) -> None:
        self._question_repo = question_repo
        self._progress_repo = progress_repo
        self._audit_repo = audit_repo
        self._node_repo = node_repo
        self._map_repo = map_repo
        self._clock = clock_service

    def execute(
        self,
        user_id: UUID,
        input_dto: ReviewQuestionInputDTO,
    ) -> ReviewQuestionResultDTO:
        """Executa o algoritmo FSRS-4.5 para botões 1..4 e registra ReviewAuditLog."""
        rating = FSRSSchedulerService.validate_rating(input_dto.rating)

        question = self._question_repo.get_by_id(input_dto.question_id)
        if question is None:
            raise QuestionNotFoundError("Pergunta não encontrada.")

        node = self._node_repo.get_by_id(question.node_id)
        if node is None:
            raise StudyNodeNotFoundError("Nó da pergunta não encontrado.")

        study_map = self._map_repo.get_by_id(node.map_id)
        if study_map is None:
            raise StudyMapNotFoundError("Mapa da pergunta não encontrado.")

        if not study_map.is_public and study_map.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para revisar esta pergunta.")

        now = self._clock.now()
        progress = self._progress_repo.get_by_user_and_question(user_id, question.id)
        if progress is None:
            progress = UserQuestionProgress(
                user_id=user_id,
                question_id=question.id,
                state="NEW",
                due_at=now,
            )

        learn_ahead_cutoff = now + _LEARN_AHEAD_WINDOW
        if progress.state != "NEW" and progress.due_at > learn_ahead_cutoff:
            raise QuestionNotDueError(
                "Esta pergunta ainda não está vencida para revisão programada."
            )

        before_state = progress.fsrs_state()
        level_before = progress.current_level
        after_state = FSRSSchedulerService.review(
            current=before_state,
            rating=rating,
            now=now,
            config=FSRSConfig(),
        )
        progress.apply_fsrs_state(after_state)
        self._progress_repo.save(progress)
        level_after = progress.current_level

        log = ReviewAuditLog(
            user_id=user_id,
            item_type="QUESTION",
            historical_collection_name=study_map.title,
            historical_topic_name=node.title,
            review_date=now.date(),
            rating=rating,
            state_before=before_state.state,
            state_after=after_state.state,
            stability_before=before_state.stability,
            stability_after=after_state.stability,
            difficulty_before=before_state.difficulty,
            difficulty_after=after_state.difficulty,
            due_before=before_state.due_at,
            due_after=after_state.due_at,
            reps_before=before_state.reps,
            lapses_before=before_state.lapses,
            step_before=before_state.step_index,
            level_before=level_before,
            level_after=level_after,
            question_id=question.id,
            map_id=study_map.id,
            node_id=node.id,
            evaluation_mode=input_dto.evaluation_mode or "MANUAL",
            student_answer=input_dto.student_answer,
            is_undone=False,
            logged_at=now,
        )
        self._audit_repo.save(log)

        delta_seconds = max(0.0, (after_state.due_at - now).total_seconds())
        return ReviewQuestionResultDTO(
            question_id=question.id,
            previous_level=level_before,
            new_level=level_after,
            new_state=after_state.state,
            new_stability=after_state.stability,
            new_difficulty=after_state.difficulty,
            next_review_at=after_state.due_at,
            next_review_date=after_state.due_at.date(),
            interval_label=FSRSSchedulerService.format_interval(delta_seconds),
            is_promoted=level_after > level_before,
            is_regressed=level_after < level_before,
        )
