"""Casos de uso da Árvore de Estudos RPG & Grafo de Aprendizado (FSRS-4.5)."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from src.application.dto.study_tree_dto import (
    ConnectNodesDTO,
    CreateStudyMapDTO,
    CreateStudyNodeDTO,
    NodePositionDTO,
    NodeStudyHubDTO,
    StudyEdgeDTO,
    StudyGraphDTO,
    StudyMapDTO,
    StudyNodeDTO,
    UpdateStudyEdgeDTO,
    UpdateStudyNodeDTO,
)
from src.application.ports.repositories import (
    IClockService,
    IKnowledgeSourceRepository,
    IQuestionProgressRepository,
    IQuestionRepository,
    IReviewAuditRepository,
    IStudyEdgeRepository,
    IStudyMapRepository,
    IStudyNodeRepository,
)
from src.domain.entities import (
    KnowledgeSource,
    Question,
    ReviewAuditLog,
    StudyEdge,
    StudyMap,
    StudyNode,
    UserQuestionProgress,
)
from src.domain.exceptions import (
    DomainValidationError,
    EmptyKnowledgeContentError,
    KnowledgeSourceNotFoundError,
    QuestionNotFoundError,
    ResourceOwnershipError,
    StudyEdgeNotFoundError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)
from src.domain.fsrs import FSRSConfig, FSRSSchedulerService, FSRSState
from src.domain.services import DAGValidatorService, StudyTreeProgressionService

_LEARN_AHEAD_WINDOW = timedelta(minutes=20)


class _FallbackClockService:
    """Relógio padrão UTC usado quando nenhum IClockService explícito é injetado."""

    def today(self) -> date:
        return datetime.now(UTC).date()

    def now(self) -> datetime:
        return datetime.now(UTC)


def _map_to_dto(study_map: StudyMap) -> StudyMapDTO:
    return StudyMapDTO(
        id=study_map.id,
        owner_id=study_map.owner_id,
        title=study_map.title,
        description=study_map.description,
        is_public=study_map.is_public,
        parent_node_id=study_map.parent_node_id,
        created_at=study_map.created_at,
        updated_at=study_map.updated_at,
    )


def _edge_to_dto(edge: StudyEdge) -> StudyEdgeDTO:
    return StudyEdgeDTO(
        id=edge.id,
        map_id=edge.map_id,
        source_node_id=edge.source_node_id,
        target_node_id=edge.target_node_id,
        required_level=edge.required_level,
    )


def _get_now(clock_service: IClockService | None) -> datetime:
    if clock_service is not None:
        return clock_service.now()
    return _FallbackClockService().now()


def _get_today(clock_service: IClockService | None) -> date:
    if clock_service is not None:
        return clock_service.today()
    return _FallbackClockService().today()


def _require_map_owner(
    map_repo: IStudyMapRepository,
    map_id: UUID,
    user_id: UUID,
    err_msg: str = "Sem permissão para alterar este mapa de estudo.",
) -> StudyMap:
    study_map = map_repo.get_by_id(map_id)
    if study_map is None:
        raise StudyMapNotFoundError(f"Mapa de estudo '{map_id}' não encontrado.")
    if study_map.owner_id != user_id:
        raise ResourceOwnershipError(err_msg)
    return study_map


def _require_node_in_map(
    node_repo: IStudyNodeRepository,
    map_id: UUID,
    node_id: UUID,
) -> StudyNode:
    node = node_repo.get_by_id(node_id)
    if node is None or node.map_id != map_id:
        raise StudyNodeNotFoundError(f"Nó '{node_id}' não encontrado no mapa.")
    return node


class CreateStudyMapUseCase:
    """Caso de uso para criação de um novo mapa de estudos raiz ou sub-mapa."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository | None = None,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo

    def execute(self, owner_id: UUID, dto: CreateStudyMapDTO) -> StudyMapDTO:
        """Cria e persiste o mapa de estudos validando parent_node_id se sub-mapa."""
        if dto.parent_node_id is not None and self.node_repo is not None:
            parent_node = self.node_repo.get_by_id(dto.parent_node_id)
            if parent_node is None:
                raise StudyNodeNotFoundError(
                    f"Nó pai '{dto.parent_node_id}' não encontrado para o sub-mapa."
                )
            parent_map = self.map_repo.get_by_id(parent_node.map_id)
            if parent_map is not None and parent_map.owner_id != owner_id:
                raise ResourceOwnershipError(
                    "Sem permissão para criar sub-mapa em nó de outro usuário."
                )

        study_map = StudyMap(
            owner_id=owner_id,
            title=dto.title,
            description=dto.description,
            is_public=dto.is_public,
            parent_node_id=dto.parent_node_id,
        )
        saved = self.map_repo.save(study_map)
        return _map_to_dto(saved)


class GetStudyMapGraphUseCase:
    """Caso de uso para carregar o grafo com níveis FSRS e desbloqueios dinâmicos."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        edge_repo: IStudyEdgeRepository,
        question_repo: IQuestionRepository,
        knowledge_repo: IKnowledgeSourceRepository,
        progress_repo: IQuestionProgressRepository,
        clock_service: IClockService | None = None,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo
        self.edge_repo = edge_repo
        self.question_repo = question_repo
        self.knowledge_repo = knowledge_repo
        self.progress_repo = progress_repo
        self.clock_service = clock_service

    def execute(self, map_id: UUID, user_id: UUID) -> StudyGraphDTO:
        """Carrega nós, arestas, contagem de materiais/perguntas e níveis FSRS."""
        study_map = self.map_repo.get_by_id(map_id)
        if study_map is None:
            raise StudyMapNotFoundError(f"Mapa de estudo '{map_id}' não encontrado.")
        if not study_map.is_public and study_map.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para acessar este mapa de estudo.")

        nodes = self.node_repo.list_by_map(map_id)
        edges = self.edge_repo.list_by_map(map_id)
        owner_maps = self.map_repo.list_by_owner(study_map.owner_id)
        submap_parent_ids = {m.parent_node_id for m in owner_maps if m.parent_node_id is not None}

        now = _get_now(self.clock_service)
        learn_ahead_cutoff = now + _LEARN_AHEAD_WINDOW

        node_questions_map: dict[UUID, list[Question]] = {}
        node_materials_count: dict[UUID, int] = {}
        all_question_ids: list[UUID] = []

        for node in nodes:
            qs = self.question_repo.list_by_node(node.id)
            mats = self.knowledge_repo.list_by_node(node.id)
            node_questions_map[node.id] = qs
            node_materials_count[node.id] = len(mats)
            all_question_ids.extend(q.id for q in qs)

        progress_map = self.progress_repo.get_by_questions(user_id, all_question_ids)

        node_levels: dict[UUID, int] = {}
        node_overdues: dict[UUID, int] = {}
        for node in nodes:
            qs = node_questions_map[node.id]
            levels: list[int] = []
            overdue = 0
            for q in qs:
                prog = progress_map.get(q.id)
                if prog is None:
                    levels.append(0)
                    overdue += 1
                else:
                    levels.append(prog.current_level)
                    if prog.state == "NEW" or prog.due_at <= learn_ahead_cutoff:
                        overdue += 1
            node_levels[node.id] = StudyTreeProgressionService.calculate_node_level(levels)
            node_overdues[node.id] = overdue

        incoming_by_target: dict[UUID, list[StudyEdge]] = {}
        for edge in edges:
            incoming_by_target.setdefault(edge.target_node_id, []).append(edge)

        node_dtos: list[StudyNodeDTO] = []
        for node in nodes:
            incoming = incoming_by_target.get(node.id, [])
            is_unlocked = StudyTreeProgressionService.evaluate_unlock_status(incoming, node_levels)
            node_dtos.append(
                StudyNodeDTO(
                    id=node.id,
                    map_id=node.map_id,
                    title=node.title,
                    description=node.description,
                    pos_x=node.pos_x,
                    pos_y=node.pos_y,
                    icon=node.icon,
                    effective_level=node_levels.get(node.id, 0),
                    is_unlocked=is_unlocked,
                    overdue_questions_count=node_overdues.get(node.id, 0),
                    has_submap=node.id in submap_parent_ids,
                    materials_count=node_materials_count.get(node.id, 0),
                    questions_count=len(node_questions_map.get(node.id, [])),
                    theory_content=node.theory_content,
                )
            )

        return StudyGraphDTO(
            map=_map_to_dto(study_map),
            nodes=node_dtos,
            edges=[_edge_to_dto(e) for e in edges],
        )


class CreateStudyNodeUseCase:
    """Caso de uso para adição de um novo Nó de Conhecimento à árvore."""

    def __init__(self, map_repo: IStudyMapRepository, node_repo: IStudyNodeRepository) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo

    def execute(self, map_id: UUID, user_id: UUID, dto: CreateStudyNodeDTO) -> StudyNodeDTO:
        """Cria um nó posicionado no mapa após validar posse."""
        _require_map_owner(
            self.map_repo, map_id, user_id, "Apenas o proprietário do mapa pode adicionar nós."
        )
        node = StudyNode(
            map_id=map_id,
            title=dto.title,
            description=dto.description,
            pos_x=dto.pos_x,
            pos_y=dto.pos_y,
            icon=dto.icon,
            theory_content=dto.theory_content,
        )
        saved = self.node_repo.save(node)
        return StudyNodeDTO(
            id=saved.id,
            map_id=saved.map_id,
            title=saved.title,
            description=saved.description,
            pos_x=saved.pos_x,
            pos_y=saved.pos_y,
            icon=saved.icon,
            effective_level=0,
            is_unlocked=True,
            overdue_questions_count=0,
            has_submap=False,
            materials_count=0,
            questions_count=0,
            theory_content=saved.theory_content,
        )


class UpdateStudyNodeUseCase:
    """Atualiza metadados (título, descrição, ícone, tomo teórico) de um Nó."""

    def __init__(self, map_repo: IStudyMapRepository, node_repo: IStudyNodeRepository) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo

    def execute(
        self,
        map_id: UUID,
        node_id: UUID,
        user_id: UUID,
        dto: UpdateStudyNodeDTO,
    ) -> StudyNode:
        """Valida posse do mapa/nó e persiste alterações."""
        _require_map_owner(
            self.map_repo, map_id, user_id, "Sem permissão para atualizar nós deste mapa."
        )
        node = _require_node_in_map(self.node_repo, map_id, node_id)

        updated = StudyNode(
            id=node.id,
            map_id=node.map_id,
            title=dto.title if dto.title is not None else node.title,
            description=dto.description if dto.description is not None else node.description,
            theory_content=(
                dto.theory_content if dto.theory_content is not None else node.theory_content
            ),
            pos_x=node.pos_x,
            pos_y=node.pos_y,
            icon=dto.icon if dto.icon is not None else node.icon,
            created_at=node.created_at,
            updated_at=datetime.now(UTC),
        )
        return self.node_repo.save(updated)


class UpdateNodeTheoryUseCase:
    """Atualiza exclusivamente o conteúdo Markdown (Tomo Teórico) de um Nó."""

    def __init__(self, map_repo: IStudyMapRepository, node_repo: IStudyNodeRepository) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo

    def execute(
        self,
        map_id: UUID,
        node_id: UUID,
        user_id: UUID,
        theory_content: str,
    ) -> StudyNode:
        """Salva o tomo teórico Markdown do nó após validar propriedade."""
        _require_map_owner(
            self.map_repo, map_id, user_id, "Apenas o proprietário do mapa pode alterar o tomo."
        )
        node = _require_node_in_map(self.node_repo, map_id, node_id)
        updated = StudyNode(
            id=node.id,
            map_id=node.map_id,
            title=node.title,
            description=node.description,
            theory_content=theory_content,
            pos_x=node.pos_x,
            pos_y=node.pos_y,
            icon=node.icon,
            created_at=node.created_at,
            updated_at=datetime.now(UTC),
        )
        return self.node_repo.save(updated)


class UpdateNodePositionsBatchUseCase:
    """Atualiza em lote as posições (x, y) dos nós ao soltar após drag-and-drop."""

    def __init__(self, map_repo: IStudyMapRepository, node_repo: IStudyNodeRepository) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo

    def execute(
        self,
        map_id: UUID,
        user_id: UUID,
        positions: list[NodePositionDTO],
    ) -> None:
        """Valida propriedade e atualiza coordenadas dos nós do mapa."""
        _require_map_owner(
            self.map_repo, map_id, user_id, "Sem permissão para alterar posições neste mapa."
        )
        valid_ids = {n.id for n in self.node_repo.list_by_map(map_id)}
        filtered = [(p.node_id, p.pos_x, p.pos_y) for p in positions if p.node_id in valid_ids]
        if filtered:
            self.node_repo.update_positions_batch(filtered)


class DeleteStudyNodeUseCase:
    """Exclui um Nó da Árvore após verificar posse exclusiva."""

    def __init__(self, map_repo: IStudyMapRepository, node_repo: IStudyNodeRepository) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo

    def execute(self, map_id: UUID, node_id: UUID, user_id: UUID) -> None:
        """Exclui o nó (cascade remove arestas, materiais e perguntas do nó)."""
        _require_map_owner(
            self.map_repo, map_id, user_id, "Sem permissão para excluir nós deste mapa."
        )
        _require_node_in_map(self.node_repo, map_id, node_id)
        self.node_repo.delete(node_id)


class ConnectStudyNodesUseCase:
    """Cria uma dependência direcionada garantindo preservação do DAG."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        edge_repo: IStudyEdgeRepository,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo
        self.edge_repo = edge_repo

    def execute(self, map_id: UUID, user_id: UUID, dto: ConnectNodesDTO) -> StudyEdgeDTO:
        """Valida aciclicidade do grafo e conecta nó origem ao nó destino."""
        _require_map_owner(
            self.map_repo,
            map_id,
            user_id,
            "Sem permissão para alterar dependências deste mapa.",
        )
        _require_node_in_map(self.node_repo, map_id, dto.source_node_id)
        _require_node_in_map(self.node_repo, map_id, dto.target_node_id)

        existing_edges = self.edge_repo.list_by_map(map_id)
        DAGValidatorService.validate_new_edge(
            existing_edges=existing_edges,
            map_id=map_id,
            source_node_id=dto.source_node_id,
            target_node_id=dto.target_node_id,
        )
        new_edge = StudyEdge(
            map_id=map_id,
            source_node_id=dto.source_node_id,
            target_node_id=dto.target_node_id,
            required_level=dto.required_level,
        )
        saved = self.edge_repo.save(new_edge)
        return _edge_to_dto(saved)


class DisconnectStudyNodesUseCase:
    """Remove uma aresta de pré-requisito da árvore."""

    def __init__(self, map_repo: IStudyMapRepository, edge_repo: IStudyEdgeRepository) -> None:
        self.map_repo = map_repo
        self.edge_repo = edge_repo

    def execute(self, map_id: UUID, edge_id: UUID, user_id: UUID) -> None:
        """Valida propriedade do mapa e exclui a aresta."""
        _require_map_owner(
            self.map_repo,
            map_id,
            user_id,
            "Sem permissão para alterar dependências deste mapa.",
        )
        edge = self.edge_repo.get_by_id(edge_id)
        if edge is None or edge.map_id != map_id:
            raise StudyEdgeNotFoundError(f"Aresta '{edge_id}' não encontrada neste mapa.")
        self.edge_repo.delete(edge_id)


class UpdateStudyEdgeUseCase:
    """Atualiza o nível mínimo exigido por uma aresta de pré-requisito."""

    def __init__(self, map_repo: IStudyMapRepository, edge_repo: IStudyEdgeRepository) -> None:
        self.map_repo = map_repo
        self.edge_repo = edge_repo

    def execute(
        self,
        map_id: UUID,
        edge_id: UUID,
        user_id: UUID,
        dto: UpdateStudyEdgeDTO,
    ) -> StudyEdgeDTO:
        """Valida posse e atualiza required_level da aresta."""
        _require_map_owner(
            self.map_repo,
            map_id,
            user_id,
            "Sem permissão para alterar dependências deste mapa.",
        )
        edge = self.edge_repo.get_by_id(edge_id)
        if edge is None or edge.map_id != map_id:
            raise StudyEdgeNotFoundError(f"Aresta '{edge_id}' não encontrada neste mapa.")

        updated = StudyEdge(
            id=edge.id,
            map_id=edge.map_id,
            source_node_id=edge.source_node_id,
            target_node_id=edge.target_node_id,
            required_level=dto.required_level,
            created_at=edge.created_at,
        )
        saved = self.edge_repo.update_edge(updated)
        return _edge_to_dto(saved)


class CreateNodeQuestionUseCase:
    """Cria uma Pergunta Aberta diretamente vinculada a um Nó da Árvore."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        question_repo: IQuestionRepository,
        progress_repo: IQuestionProgressRepository,
        clock_service: IClockService | None = None,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo
        self.question_repo = question_repo
        self.progress_repo = progress_repo
        self.clock_service = clock_service

    def execute(
        self,
        map_id: UUID,
        node_id: UUID,
        user_id: UUID,
        prompt: str,
        expected_answer: str,
    ) -> dict[str, object]:
        """Cria pergunta e inicializa estado FSRS NEW para o proprietário."""
        _require_map_owner(
            self.map_repo, map_id, user_id, "Sem permissão para criar perguntas neste nó."
        )
        node = _require_node_in_map(self.node_repo, map_id, node_id)

        now = _get_now(self.clock_service)
        question = Question(
            owner_id=user_id,
            node_id=node.id,
            prompt=prompt,
            expected_answer=expected_answer,
            created_at=now.date(),
        )
        self.question_repo.save(question)
        progress = UserQuestionProgress(
            user_id=user_id,
            question_id=question.id,
            state="NEW",
            due_at=now,
        )
        self.progress_repo.save(progress)
        return {
            "id": question.id,
            "node_id": question.node_id,
            "prompt": question.prompt,
            "expected_answer": question.expected_answer,
            "created_at": question.created_at.isoformat(),
        }


class DeleteNodeQuestionUseCase:
    """Exclui uma Pergunta Aberta pertencente a um Nó da Árvore."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        question_repo: IQuestionRepository,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo
        self.question_repo = question_repo

    def execute(
        self,
        map_id: UUID,
        node_id: UUID,
        user_id: UUID,
        question_id: UUID,
    ) -> None:
        """Valida posse do mapa/nó e exclui a pergunta."""
        _require_map_owner(
            self.map_repo, map_id, user_id, "Sem permissão para excluir perguntas deste nó."
        )
        _require_node_in_map(self.node_repo, map_id, node_id)
        question = self.question_repo.get_by_id(question_id)
        if question is None or question.node_id != node_id:
            raise QuestionNotFoundError(f"Pergunta '{question_id}' não encontrada neste nó.")
        self.question_repo.delete(question_id)


class CreateNodeMaterialUseCase:
    """Adiciona um material de apoio local (texto/PDF extraído) a um Nó."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        knowledge_repo: IKnowledgeSourceRepository,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo
        self.knowledge_repo = knowledge_repo

    def execute(
        self,
        map_id: UUID,
        node_id: UUID,
        user_id: UUID,
        title: str,
        raw_text: str,
        content_type: str = "TEXT",
    ) -> dict[str, object]:
        """Persiste material didático vinculado diretamente ao Nó."""
        _require_map_owner(
            self.map_repo, map_id, user_id, "Sem permissão para adicionar materiais a este nó."
        )
        _require_node_in_map(self.node_repo, map_id, node_id)

        cleaned = (raw_text or "").strip()
        if not cleaned:
            raise EmptyKnowledgeContentError("O conteúdo do material não pode ser vazio.")

        source = KnowledgeSource(
            owner_id=user_id,
            node_id=node_id,
            title=title,
            content_type=(content_type or "TEXT").strip().upper(),
            char_count=len(cleaned),
            raw_text=cleaned,
        )
        saved = self.knowledge_repo.save(source)
        return {
            "id": saved.id,
            "node_id": saved.node_id,
            "title": saved.title,
            "content_type": saved.content_type,
            "raw_text": saved.raw_text,
            "char_count": saved.char_count,
            "created_at": saved.created_at.isoformat(),
        }


class DeleteNodeMaterialUseCase:
    """Remove um material de estudo vinculado a um Nó."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        knowledge_repo: IKnowledgeSourceRepository,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo
        self.knowledge_repo = knowledge_repo

    def execute(
        self,
        map_id: UUID,
        node_id: UUID,
        user_id: UUID,
        material_id: UUID,
    ) -> None:
        """Valida propriedade e remove o material do nó."""
        _require_map_owner(
            self.map_repo, map_id, user_id, "Sem permissão para excluir materiais deste nó."
        )
        _require_node_in_map(self.node_repo, map_id, node_id)
        source = self.knowledge_repo.get_by_id(material_id)
        if source is None or source.node_id != node_id:
            raise KnowledgeSourceNotFoundError(f"Material '{material_id}' não encontrado neste nó.")
        self.knowledge_repo.delete(material_id)


class ReviewNodeQuestionUseCase:
    """Processa revisão FSRS-4.5 de uma questão dentro do Grimório do Nó (com Treino Livre)."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        question_repo: IQuestionRepository,
        progress_repo: IQuestionProgressRepository,
        edge_repo: IStudyEdgeRepository,
        audit_repo: IReviewAuditRepository,
        clock_service: IClockService | None = None,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo
        self.question_repo = question_repo
        self.progress_repo = progress_repo
        self.edge_repo = edge_repo
        self.audit_repo = audit_repo
        self.clock_service = clock_service

    def execute(
        self,
        map_id: UUID,
        node_id: UUID,
        user_id: UUID,
        question_id: UUID,
        rating: int | None = None,
        difficulty: str | None = None,
        student_answer: str | None = None,
        evaluation_mode: str = "MANUAL",
    ) -> dict[str, object]:
        """Executa revisão FSRS (ou Modo Treino Livre se agendada para o futuro)."""
        study_map = self.map_repo.get_by_id(map_id)
        if study_map is None:
            raise StudyMapNotFoundError(f"Mapa de estudo '{map_id}' não encontrado.")
        if not study_map.is_public and study_map.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para revisar questões deste mapa.")

        node = _require_node_in_map(self.node_repo, map_id, node_id)
        question = self.question_repo.get_by_id(question_id)
        if question is None or question.node_id != node_id:
            raise QuestionNotFoundError(f"Pergunta '{question_id}' não encontrada neste nó.")

        resolved_rating = self._resolve_rating(rating=rating, difficulty=difficulty)
        now = _get_now(self.clock_service)
        today = _get_today(self.clock_service)

        progress = self.progress_repo.get_by_user_and_question(user_id, question_id)
        if progress is None:
            progress = UserQuestionProgress(
                user_id=user_id,
                question_id=question_id,
                state="NEW",
                due_at=now,
            )

        node_questions = self.question_repo.list_by_node(node_id)
        all_node_q_ids = [q.id for q in node_questions]
        progress_map = self.progress_repo.get_by_questions(user_id, all_node_q_ids)

        old_q_level = progress.current_level
        old_levels = [
            progress_map[qid].current_level if qid in progress_map else 0 for qid in all_node_q_ids
        ]
        old_node_level = StudyTreeProgressionService.calculate_node_level(old_levels)

        is_training_only = progress.state == "REVIEW" and progress.due_at.date() > today

        if is_training_only:
            after_state = progress.fsrs_state()
            new_q_level = progress.current_level
            delta_sec = max(0.0, (after_state.due_at - now).total_seconds())
            interval_label = FSRSSchedulerService.format_interval(delta_sec)
            interval_days = round(after_state.stability, 1)
        else:
            before_state = progress.fsrs_state()
            after_state = FSRSSchedulerService.review(
                current=before_state,
                rating=resolved_rating,
                now=now,
                config=FSRSConfig(),
            )
            progress.apply_fsrs_state(after_state)
            self.progress_repo.save(progress)
            new_q_level = progress.current_level
            delta_sec = max(0.0, (after_state.due_at - now).total_seconds())
            interval_label = FSRSSchedulerService.format_interval(delta_sec)
            interval_days = round(after_state.stability, 1)

            self.audit_repo.save(
                ReviewAuditLog(
                    user_id=user_id,
                    item_type="QUESTION",
                    historical_collection_name=study_map.title,
                    historical_topic_name=node.title,
                    review_date=today,
                    rating=resolved_rating,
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
                    level_before=old_q_level,
                    level_after=new_q_level,
                    question_id=question.id,
                    map_id=study_map.id,
                    node_id=node.id,
                    evaluation_mode=evaluation_mode or "MANUAL",
                    student_answer=student_answer,
                    is_undone=False,
                    logged_at=now,
                )
            )

        new_levels = [
            new_q_level
            if qid == question_id
            else (progress_map[qid].current_level if qid in progress_map else 0)
            for qid in all_node_q_ids
        ]
        new_node_level = StudyTreeProgressionService.calculate_node_level(new_levels)
        leveled_up = new_node_level > old_node_level

        unlocked_node_ids = self._compute_newly_unlocked_nodes(
            map_id=map_id,
            source_node_id=node_id,
            old_node_level=old_node_level,
            new_node_level=new_node_level,
            user_id=user_id,
        )

        mastered_count = sum(1 for lvl in new_levels if lvl >= 1)
        node_progress_percent = (
            round((mastered_count / len(new_levels)) * 100, 1) if new_levels else 0.0
        )

        return {
            "question_id": str(question_id),
            "id": question_id,
            "previous_level": old_q_level,
            "new_level": new_q_level,
            "current_question_level": new_q_level,
            "new_state": after_state.state,
            "new_stability": round(after_state.stability, 2),
            "new_difficulty": round(after_state.difficulty, 2),
            "next_review_at": after_state.due_at.isoformat(),
            "next_review_date": after_state.due_at.date().isoformat(),
            "interval_days": interval_days,
            "interval_label": interval_label,
            "is_promoted": new_q_level > old_q_level,
            "is_regressed": new_q_level < old_q_level,
            "is_training_only": is_training_only,
            "old_node_level": old_node_level,
            "new_node_level": new_node_level,
            "node_effective_level": new_node_level,
            "leveled_up": leveled_up,
            "node_is_mastered": new_node_level >= 1,
            "node_progress_percent": node_progress_percent,
            "unlocked_node_ids": [str(uid) for uid in unlocked_node_ids],
        }

    @staticmethod
    def _resolve_rating(rating: int | None, difficulty: str | None) -> int:
        if rating is not None:
            return FSRSSchedulerService.validate_rating(rating)
        if difficulty is not None and difficulty.strip():
            return FSRSSchedulerService.parse_difficulty_label(difficulty)
        raise DomainValidationError(
            "É obrigatório fornecer 'rating' (1..4) ou 'difficulty' para revisão FSRS."
        )

    def _compute_newly_unlocked_nodes(
        self,
        map_id: UUID,
        source_node_id: UUID,
        old_node_level: int,
        new_node_level: int,
        user_id: UUID,
    ) -> list[UUID]:
        if new_node_level <= old_node_level:
            return []
        all_nodes = self.node_repo.list_by_map(map_id)
        all_edges = self.edge_repo.list_by_map(map_id)
        outgoing = [e for e in all_edges if e.source_node_id == source_node_id]
        if not outgoing:
            return []

        node_levels: dict[UUID, int] = {source_node_id: new_node_level}
        unlocked: list[UUID] = []
        for out_edge in outgoing:
            if not (old_node_level < out_edge.required_level <= new_node_level):
                continue
            target_id = out_edge.target_node_id
            incoming = [e for e in all_edges if e.target_node_id == target_id]
            for in_edge in incoming:
                src_id = in_edge.source_node_id
                if src_id not in node_levels:
                    qs = self.question_repo.list_by_node(src_id)
                    q_ids = [q.id for q in qs]
                    p_map = self.progress_repo.get_by_questions(user_id, q_ids)
                    lvls = [p_map[qid].current_level if qid in p_map else 0 for qid in q_ids]
                    node_levels[src_id] = StudyTreeProgressionService.calculate_node_level(lvls)
            if StudyTreeProgressionService.evaluate_unlock_status(incoming, node_levels):
                if any(n.id == target_id for n in all_nodes):
                    unlocked.append(target_id)
        return unlocked


class GetNodeStudyHubUseCase:
    """Carrega dados completos do Grimório de Estudo do Nó com previsões FSRS."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        progress_repo: IQuestionProgressRepository,
        question_repo: IQuestionRepository,
        knowledge_repo: IKnowledgeSourceRepository,
        clock_service: IClockService | None = None,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo
        self.progress_repo = progress_repo
        self.question_repo = question_repo
        self.knowledge_repo = knowledge_repo
        self.clock_service = clock_service

    def execute(self, map_id: UUID, user_id: UUID, node_id: UUID) -> NodeStudyHubDTO:
        """Retorna nó, materiais didáticos e perguntas abertas com preview FSRS."""
        study_map = self.map_repo.get_by_id(map_id)
        if study_map is None:
            raise StudyMapNotFoundError(f"Mapa de estudo '{map_id}' não encontrado.")
        if not study_map.is_public and study_map.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para acessar os conteúdos deste nó.")

        node = _require_node_in_map(self.node_repo, map_id, node_id)
        now = _get_now(self.clock_service)
        learn_ahead_cutoff = now + _LEARN_AHEAD_WINDOW

        questions = self.question_repo.list_by_node(node_id)
        materials = self.knowledge_repo.list_by_node(node_id)
        all_q_ids = [q.id for q in questions]
        progress_map = self.progress_repo.get_by_questions(user_id, all_q_ids)

        srs_levels = [
            progress_map[qid].current_level if qid in progress_map else 0 for qid in all_q_ids
        ]
        effective_level = StudyTreeProgressionService.calculate_node_level(srs_levels)

        owner_maps = self.map_repo.list_by_owner(study_map.owner_id)
        has_submap = any(m.parent_node_id == node_id for m in owner_maps)

        material_dicts: list[dict[str, object]] = [
            {
                "id": str(m.id),
                "node_id": str(m.node_id),
                "title": m.title,
                "content_type": m.content_type,
                "char_count": m.char_count,
                "raw_text": m.raw_text,
                "created_at": m.created_at.isoformat(),
            }
            for m in materials
        ]

        due_questions: list[dict[str, object]] = []
        all_questions_dicts: list[dict[str, object]] = []
        overdue_count = 0

        for q in questions:
            prog = progress_map.get(q.id)
            fsrs_state = (
                prog.fsrs_state()
                if prog is not None
                else FSRSState(state="NEW", stability=0.0, difficulty=0.0, due_at=now)
            )
            cur_lvl = prog.current_level if prog is not None else 0
            is_due = prog is None or prog.state == "NEW" or prog.due_at <= learn_ahead_cutoff
            if is_due:
                overdue_count += 1
            previews = FSRSSchedulerService.preview_intervals(fsrs_state, now, FSRSConfig())

            q_dict: dict[str, object] = {
                "id": str(q.id),
                "question_id": str(q.id),
                "node_id": str(q.node_id),
                "prompt": q.prompt,
                "expected_answer": q.expected_answer,
                "state": fsrs_state.state,
                "stability": round(fsrs_state.stability, 2),
                "difficulty": round(fsrs_state.difficulty, 2),
                "current_level": cur_lvl,
                "due_at": fsrs_state.due_at.isoformat(),
                "next_review_date": fsrs_state.due_at.date().isoformat(),
                "is_due": is_due,
                "preview_intervals": {str(k): v for k, v in previews.items()},
            }
            all_questions_dicts.append(q_dict)
            if is_due:
                due_questions.append(q_dict)

        node_dto = StudyNodeDTO(
            id=node.id,
            map_id=node.map_id,
            title=node.title,
            description=node.description,
            pos_x=node.pos_x,
            pos_y=node.pos_y,
            icon=node.icon,
            effective_level=effective_level,
            is_unlocked=True,
            overdue_questions_count=overdue_count,
            has_submap=has_submap,
            materials_count=len(material_dicts),
            questions_count=len(all_questions_dicts),
            theory_content=node.theory_content,
        )

        return NodeStudyHubDTO(
            node=node_dto,
            materials=material_dicts,
            due_questions=due_questions,
            all_questions=all_questions_dicts,
        )
