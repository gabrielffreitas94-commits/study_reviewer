"""Controladores REST da Árvore de Estudos RPG & Grafo de Aprendizado (FSRS-4.5)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyDeckRepository,
    SqlAlchemyFlashcardRepository,
    SqlAlchemyKnowledgeSourceRepository,
    SqlAlchemyQuestionProgressRepository,
    SqlAlchemyQuestionRepository,
    SqlAlchemyReviewAuditRepository,
    SqlAlchemyStudyEdgeRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
)
from src.application.dto.study_tree_dto import (
    ConnectNodesDTO,
    CreateStudyMapDTO,
    CreateStudyNodeDTO,
    NodePositionDTO,
    StudyEdgeDTO,
    StudyNodeDTO,
    UpdateStudyEdgeDTO,
    UpdateStudyNodeDTO,
)
from src.application.use_cases.sample_study_map_use_case import (
    CreateSampleMathStudyMapUseCase,
)
from src.application.use_cases.study_tree_use_cases import (
    ConnectStudyNodesUseCase,
    CreateNodeMaterialUseCase,
    CreateNodeQuestionUseCase,
    CreateStudyMapUseCase,
    CreateStudyNodeUseCase,
    DeleteNodeMaterialUseCase,
    DeleteNodeQuestionUseCase,
    DeleteStudyNodeUseCase,
    DisconnectStudyNodesUseCase,
    GetNodeStudyHubUseCase,
    GetStudyMapGraphUseCase,
    ReviewNodeQuestionUseCase,
    UpdateNodePositionsBatchUseCase,
    UpdateNodeTheoryUseCase,
    UpdateStudyEdgeUseCase,
    UpdateStudyNodeUseCase,
)
from src.domain.entities import User
from src.domain.exceptions import (
    CrossMapEdgeError,
    CyclicDependencyError,
    DomainValidationError,
    EmptyKnowledgeContentError,
    KnowledgeSourceNotFoundError,
    QuestionNotFoundError,
    ResourceOwnershipError,
    SelfReferencingEdgeError,
    StudyEdgeNotFoundError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)
from src.infrastructure.clock import system_clock
from src.infrastructure.database import get_db
from src.infrastructure.security.dependencies import get_current_user

_study_tree_base_router = APIRouter()


class CreateStudyMapRequest(BaseModel):
    """Payload para criar Mapa ou Sub-mapa RPG."""

    title: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    is_public: bool = Field(default=False)
    parent_node_id: UUID | None = Field(default=None)


class CreateStudyNodeRequest(BaseModel):
    """Payload para criar Nó de Estudo no Canvas."""

    title: str = Field(..., min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    pos_x: float = Field(default=0.0)
    pos_y: float = Field(default=0.0)
    icon: str = Field(default="brain", max_length=50)


class UpdateStudyNodeRequest(BaseModel):
    """Payload parcial de edição de Nó."""

    title: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    icon: str | None = Field(default=None, max_length=50)


class UpdateNodeTheoryRequest(BaseModel):
    """Payload para salvar conteúdo Markdown do Tomo Teórico."""

    theory_content: str = Field(default="", max_length=50_000)


class CreateNodeQuestionRequest(BaseModel):
    """Payload para adicionar Pergunta Aberta em um Nó."""

    prompt: str = Field(default="", max_length=10_000)
    statement: str = Field(default="", max_length=10_000)
    expected_answer: str = Field(..., min_length=1, max_length=10_000)


class BatchCreateNodeQuestionsRequest(BaseModel):
    """Payload para criação em lote de Perguntas Abertas no Nó."""

    questions: list[CreateNodeQuestionRequest] = Field(..., min_length=1)


class ReviewNodeQuestionRequest(BaseModel):
    """Payload FSRS-4.5 no Grimório do Nó (rating 1..4 ou label again/hard/good/easy)."""

    rating: int | None = Field(default=None, ge=1, le=4)
    difficulty: str | None = Field(default=None, max_length=20)
    student_answer: str | None = Field(default=None)
    evaluation_mode: str = Field(default="MANUAL", max_length=50)


class CreateNodeMaterialRequest(BaseModel):
    """Payload para criar material didático de apoio no Nó."""

    title: str = Field(..., min_length=2, max_length=200)
    raw_text: str = Field(default="", max_length=100_000)
    content_type: str = Field(default="TEXT", max_length=20)


class NodePositionItem(BaseModel):
    """Item individual de posicionamento no Canvas."""

    node_id: UUID
    pos_x: float
    pos_y: float


class UpdatePositionsBatchRequest(BaseModel):
    """Lista de coordenadas atualizadas dos nós."""

    positions: list[NodePositionItem] = Field(..., min_length=1)


class ConnectNodesRequest(BaseModel):
    """Payload para criação de aresta direcionada no DAG."""

    source_node_id: UUID
    target_node_id: UUID
    required_level: int = Field(default=1, ge=1, le=6)


class UpdateStudyEdgeRequest(BaseModel):
    """Payload para alterar nível mínimo da aresta."""

    required_level: int = Field(..., ge=1, le=6)


def _serialize_node(node: StudyNodeDTO) -> dict[str, Any]:
    return {
        "id": str(node.id),
        "map_id": str(node.map_id),
        "title": node.title,
        "description": node.description,
        "pos_x": node.pos_x,
        "pos_y": node.pos_y,
        "icon": node.icon,
        "effective_level": node.effective_level,
        "is_unlocked": node.is_unlocked,
        "overdue_questions_count": node.overdue_questions_count,
        "has_submap": node.has_submap,
        "materials_count": node.materials_count,
        "questions_count": node.questions_count,
        "theory_content": node.theory_content,
    }


def _serialize_edge(edge: StudyEdgeDTO) -> dict[str, Any]:
    return {
        "id": str(edge.id),
        "map_id": str(edge.map_id),
        "source_node_id": str(edge.source_node_id),
        "target_node_id": str(edge.target_node_id),
        "required_level": edge.required_level,
    }


@_study_tree_base_router.post(
    "/study-maps/sample-math",
    status_code=status.HTTP_201_CREATED,
)
def create_sample_math_study_map(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cria Árvore RPG e Baralho modelo de Matemática Aplicada."""
    use_case = CreateSampleMathStudyMapUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        edge_repo=SqlAlchemyStudyEdgeRepository(db),
        source_repo=SqlAlchemyKnowledgeSourceRepository(db),
        question_repo=SqlAlchemyQuestionRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        deck_repo=SqlAlchemyDeckRepository(db),
        flashcard_repo=SqlAlchemyFlashcardRepository(db),
        clock_service=system_clock,
    )
    study_map = use_case.execute(user_id=current_user.id)
    db.commit()
    return {
        "id": str(study_map.id),
        "title": study_map.title,
        "description": study_map.description,
        "message": "Árvore de Matemática Aplicada e baralho modelo gerados com sucesso!",
    }


@_study_tree_base_router.get("/study-maps")
def list_study_maps(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Lista todos os mapas de estudo pertencentes ao usuário autenticado."""
    maps = SqlAlchemyStudyMapRepository(db).list_by_owner(current_user.id)
    return [
        {
            "id": str(m.id),
            "owner_id": str(m.owner_id),
            "title": m.title,
            "description": m.description,
            "is_public": m.is_public,
            "parent_node_id": str(m.parent_node_id) if m.parent_node_id else None,
            "is_submap": m.is_submap,
            "created_at": m.created_at.isoformat(),
            "updated_at": m.updated_at.isoformat(),
        }
        for m in maps
    ]


@_study_tree_base_router.post("/study-maps", status_code=status.HTTP_201_CREATED)
def create_study_map(
    payload: CreateStudyMapRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cria novo mapa de estudos (ou sub-mapa vinculado a parent_node_id)."""
    use_case = CreateStudyMapUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
    )
    try:
        dto = CreateStudyMapDTO(
            title=payload.title,
            description=payload.description,
            is_public=payload.is_public,
            parent_node_id=payload.parent_node_id,
        )
        saved = use_case.execute(owner_id=current_user.id, dto=dto)
        db.commit()
        return {
            "id": str(saved.id),
            "owner_id": str(saved.owner_id),
            "title": saved.title,
            "description": saved.description,
            "is_public": saved.is_public,
            "parent_node_id": str(saved.parent_node_id) if saved.parent_node_id else None,
            "created_at": saved.created_at.isoformat(),
        }
    except StudyNodeNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@_study_tree_base_router.get("/study-maps/{map_id}")
def get_study_map_graph(
    map_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retorna grafo completo da Árvore de Estudos com níveis FSRS e desbloqueios."""
    use_case = GetStudyMapGraphUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        edge_repo=SqlAlchemyStudyEdgeRepository(db),
        question_repo=SqlAlchemyQuestionRepository(db),
        knowledge_repo=SqlAlchemyKnowledgeSourceRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        clock_service=system_clock,
    )
    try:
        graph = use_case.execute(map_id=map_id, user_id=current_user.id)
        return {
            "map": {
                "id": str(graph.map.id),
                "owner_id": str(graph.map.owner_id),
                "title": graph.map.title,
                "description": graph.map.description,
                "is_public": graph.map.is_public,
                "parent_node_id": (
                    str(graph.map.parent_node_id) if graph.map.parent_node_id else None
                ),
            },
            "nodes": [_serialize_node(n) for n in graph.nodes],
            "edges": [_serialize_edge(e) for e in graph.edges],
        }
    except StudyMapNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@_study_tree_base_router.delete("/study-maps/{map_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_study_map(
    map_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Remove um mapa de estudo e seus nós/arestas/perguntas em cascata."""
    map_repo = SqlAlchemyStudyMapRepository(db)
    existing = map_repo.get_by_id(map_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapa não encontrado.")
    if existing.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso negado.")
    map_repo.delete(map_id)
    db.commit()


@_study_tree_base_router.post(
    "/study-maps/{map_id}/nodes",
    status_code=status.HTTP_201_CREATED,
)
def create_study_node(
    map_id: UUID,
    payload: CreateStudyNodeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cria novo nó posicionado no Canvas."""
    use_case = CreateStudyNodeUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
    )
    try:
        dto = CreateStudyNodeDTO(
            title=payload.title,
            description=payload.description,
            pos_x=payload.pos_x,
            pos_y=payload.pos_y,
            icon=payload.icon,
        )
        node = use_case.execute(map_id=map_id, user_id=current_user.id, dto=dto)
        db.commit()
        return _serialize_node(node)
    except StudyMapNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@_study_tree_base_router.patch("/study-maps/{map_id}/nodes/positions-batch")
@_study_tree_base_router.put("/study-maps/{map_id}/nodes/positions-batch")
def update_positions_batch(
    map_id: UUID,
    payload: UpdatePositionsBatchRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Salva coordenadas (x, y) em lote após drag-and-drop."""
    use_case = UpdateNodePositionsBatchUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
    )
    try:
        dtos = [
            NodePositionDTO(node_id=item.node_id, pos_x=item.pos_x, pos_y=item.pos_y)
            for item in payload.positions
        ]
        use_case.execute(map_id=map_id, user_id=current_user.id, positions=dtos)
        db.commit()
        return {"status": "ok"}
    except StudyMapNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@_study_tree_base_router.patch("/study-maps/{map_id}/nodes/{node_id}")
@_study_tree_base_router.put("/study-maps/{map_id}/nodes/{node_id}")
def update_study_node(
    map_id: UUID,
    node_id: UUID,
    payload: UpdateStudyNodeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Atualiza metadados (título, descrição, ícone) de um nó."""
    use_case = UpdateStudyNodeUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
    )
    try:
        dto = UpdateStudyNodeDTO(
            title=payload.title,
            description=payload.description,
            icon=payload.icon,
        )
        saved = use_case.execute(
            map_id=map_id,
            node_id=node_id,
            user_id=current_user.id,
            dto=dto,
        )
        db.commit()
        return {
            "id": str(saved.id),
            "map_id": str(saved.map_id),
            "title": saved.title,
            "description": saved.description,
            "pos_x": saved.pos_x,
            "pos_y": saved.pos_y,
            "icon": saved.icon,
        }
    except (StudyMapNotFoundError, StudyNodeNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@_study_tree_base_router.delete(
    "/study-maps/{map_id}/nodes/{node_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_study_node(
    map_id: UUID,
    node_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Remove um nó da árvore de estudos."""
    use_case = DeleteStudyNodeUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
    )
    try:
        use_case.execute(map_id=map_id, node_id=node_id, user_id=current_user.id)
        db.commit()
    except (StudyMapNotFoundError, StudyNodeNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@_study_tree_base_router.patch("/study-maps/{map_id}/nodes/{node_id}/theory")
def update_node_theory(
    map_id: UUID,
    node_id: UUID,
    payload: UpdateNodeTheoryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Salva o Tomo Teórico Markdown do nó."""
    use_case = UpdateNodeTheoryUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
    )
    try:
        saved = use_case.execute(
            map_id=map_id,
            node_id=node_id,
            user_id=current_user.id,
            theory_content=payload.theory_content,
        )
        db.commit()
        return {"id": str(saved.id), "theory_content": saved.theory_content}
    except (StudyMapNotFoundError, StudyNodeNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@_study_tree_base_router.post(
    "/study-maps/{map_id}/nodes/{node_id}/questions",
    status_code=status.HTTP_201_CREATED,
)
def create_node_question(
    map_id: UUID,
    node_id: UUID,
    payload: CreateNodeQuestionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cria nova Pergunta Aberta diretamente vinculada ao nó."""
    effective_prompt = (payload.prompt or payload.statement).strip()
    if not effective_prompt:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="O enunciado da pergunta não pode ser vazio.",
        )
    use_case = CreateNodeQuestionUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        question_repo=SqlAlchemyQuestionRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        clock_service=system_clock,
    )
    try:
        res = use_case.execute(
            map_id=map_id,
            node_id=node_id,
            user_id=current_user.id,
            prompt=effective_prompt,
            expected_answer=payload.expected_answer.strip(),
        )
        db.commit()
        return {
            "id": str(res["id"]),
            "question_id": str(res["id"]),
            "node_id": str(res["node_id"]),
            "prompt": res["prompt"],
            "expected_answer": res["expected_answer"],
            "created_at": res["created_at"],
        }
    except (StudyMapNotFoundError, StudyNodeNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@_study_tree_base_router.post(
    "/study-maps/{map_id}/nodes/{node_id}/questions/batch",
    status_code=status.HTTP_201_CREATED,
)
def batch_create_node_questions(
    map_id: UUID,
    node_id: UUID,
    payload: BatchCreateNodeQuestionsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cria múltiplas Perguntas Abertas em lote vinculadas ao nó."""
    use_case = CreateNodeQuestionUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        question_repo=SqlAlchemyQuestionRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        clock_service=system_clock,
    )
    created_items: list[dict[str, Any]] = []
    try:
        for item in payload.questions:
            effective_prompt = (item.prompt or item.statement).strip()
            if not effective_prompt:
                raise DomainValidationError("Enunciado não pode ser vazio.")
            res = use_case.execute(
                map_id=map_id,
                node_id=node_id,
                user_id=current_user.id,
                prompt=effective_prompt,
                expected_answer=item.expected_answer.strip(),
            )
            created_items.append(
                {
                    "id": str(res["id"]),
                    "question_id": str(res["id"]),
                    "prompt": res["prompt"],
                    "expected_answer": res["expected_answer"],
                }
            )
        db.commit()
        return {"created_count": len(created_items), "questions": created_items}
    except (StudyMapNotFoundError, StudyNodeNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@_study_tree_base_router.delete(
    "/study-maps/{map_id}/nodes/{node_id}/questions/{question_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_node_question(
    map_id: UUID,
    node_id: UUID,
    question_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Remove pergunta vinculada ao nó."""
    use_case = DeleteNodeQuestionUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        question_repo=SqlAlchemyQuestionRepository(db),
    )
    try:
        use_case.execute(
            map_id=map_id,
            node_id=node_id,
            user_id=current_user.id,
            question_id=question_id,
        )
        db.commit()
    except (StudyMapNotFoundError, StudyNodeNotFoundError, QuestionNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@_study_tree_base_router.post("/study-maps/{map_id}/nodes/{node_id}/questions/{question_id}/review")
def review_node_question(
    map_id: UUID,
    node_id: UUID,
    question_id: UUID,
    payload: ReviewNodeQuestionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Submete revisão FSRS-4.5 no Grimório do nó com suporte a Modo Treino Livre."""
    use_case = ReviewNodeQuestionUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        question_repo=SqlAlchemyQuestionRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        edge_repo=SqlAlchemyStudyEdgeRepository(db),
        audit_repo=SqlAlchemyReviewAuditRepository(db),
        clock_service=system_clock,
    )
    try:
        res = use_case.execute(
            map_id=map_id,
            node_id=node_id,
            user_id=current_user.id,
            question_id=question_id,
            rating=payload.rating,
            difficulty=payload.difficulty,
            student_answer=payload.student_answer,
            evaluation_mode=payload.evaluation_mode,
        )
        db.commit()
        return {k: (str(v) if isinstance(v, UUID) else v) for k, v in res.items()}
    except (StudyMapNotFoundError, StudyNodeNotFoundError, QuestionNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@_study_tree_base_router.post(
    "/study-maps/{map_id}/nodes/{node_id}/materials",
    status_code=status.HTTP_201_CREATED,
)
def create_node_material(
    map_id: UUID,
    node_id: UUID,
    payload: CreateNodeMaterialRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Adiciona material de apoio local ao nó sem fragmentação por IA."""
    use_case = CreateNodeMaterialUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        knowledge_repo=SqlAlchemyKnowledgeSourceRepository(db),
    )
    try:
        res = use_case.execute(
            map_id=map_id,
            node_id=node_id,
            user_id=current_user.id,
            title=payload.title,
            raw_text=payload.raw_text,
            content_type=payload.content_type,
        )
        db.commit()
        return {
            "id": str(res["id"]),
            "material_id": str(res["id"]),
            "node_id": str(res["node_id"]),
            "title": res["title"],
            "content_type": res["content_type"],
            "raw_text": res["raw_text"],
            "char_count": res["char_count"],
            "created_at": res["created_at"],
        }
    except (StudyMapNotFoundError, StudyNodeNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (EmptyKnowledgeContentError, DomainValidationError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@_study_tree_base_router.delete(
    "/study-maps/{map_id}/nodes/{node_id}/materials/{material_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_node_material(
    map_id: UUID,
    node_id: UUID,
    material_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Remove material de estudo do nó."""
    use_case = DeleteNodeMaterialUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        knowledge_repo=SqlAlchemyKnowledgeSourceRepository(db),
    )
    try:
        use_case.execute(
            map_id=map_id,
            node_id=node_id,
            user_id=current_user.id,
            material_id=material_id,
        )
        db.commit()
    except (
        StudyMapNotFoundError,
        StudyNodeNotFoundError,
        KnowledgeSourceNotFoundError,
    ) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@_study_tree_base_router.post(
    "/study-maps/{map_id}/edges",
    status_code=status.HTTP_201_CREATED,
)
def connect_study_nodes(
    map_id: UUID,
    payload: ConnectNodesRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cria aresta de pré-requisito preservando invariante DAG."""
    use_case = ConnectStudyNodesUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        edge_repo=SqlAlchemyStudyEdgeRepository(db),
    )
    try:
        dto = ConnectNodesDTO(
            source_node_id=payload.source_node_id,
            target_node_id=payload.target_node_id,
            required_level=payload.required_level,
        )
        edge = use_case.execute(map_id=map_id, user_id=current_user.id, dto=dto)
        db.commit()
        return _serialize_edge(edge)
    except (StudyMapNotFoundError, StudyNodeNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (
        CyclicDependencyError,
        SelfReferencingEdgeError,
        CrossMapEdgeError,
        DomainValidationError,
    ) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@_study_tree_base_router.patch("/study-maps/{map_id}/edges/{edge_id}")
def update_study_edge(
    map_id: UUID,
    edge_id: UUID,
    payload: UpdateStudyEdgeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Atualiza nível mínimo exigido na aresta."""
    use_case = UpdateStudyEdgeUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        edge_repo=SqlAlchemyStudyEdgeRepository(db),
    )
    try:
        edge = use_case.execute(
            map_id=map_id,
            edge_id=edge_id,
            user_id=current_user.id,
            dto=UpdateStudyEdgeDTO(required_level=payload.required_level),
        )
        db.commit()
        return _serialize_edge(edge)
    except (StudyMapNotFoundError, StudyEdgeNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@_study_tree_base_router.delete(
    "/study-maps/{map_id}/edges/{edge_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def disconnect_study_nodes(
    map_id: UUID,
    edge_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Remove uma aresta do mapa."""
    use_case = DisconnectStudyNodesUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        edge_repo=SqlAlchemyStudyEdgeRepository(db),
    )
    try:
        use_case.execute(map_id=map_id, edge_id=edge_id, user_id=current_user.id)
        db.commit()
    except (StudyMapNotFoundError, StudyEdgeNotFoundError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@_study_tree_base_router.get("/study-maps/{map_id}/nodes/{node_id}/hub")
@_study_tree_base_router.get("/study-maps/{map_id}/nodes/{node_id}/study-hub")
def get_node_study_hub(
    map_id: UUID,
    node_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Consolida materiais, questões e preview FSRS de um nó para o painel do canvas."""
    use_case = GetNodeStudyHubUseCase(
        map_repo=SqlAlchemyStudyMapRepository(db),
        node_repo=SqlAlchemyStudyNodeRepository(db),
        progress_repo=SqlAlchemyQuestionProgressRepository(db),
        question_repo=SqlAlchemyQuestionRepository(db),
        knowledge_repo=SqlAlchemyKnowledgeSourceRepository(db),
        clock_service=system_clock,
    )
    try:
        hub = use_case.execute(map_id=map_id, user_id=current_user.id, node_id=node_id)
        return {
            "node": _serialize_node(hub.node),
            "materials": hub.materials,
            "due_questions": hub.due_questions,
            "all_questions": hub.all_questions,
        }
    except (StudyMapNotFoundError, StudyNodeNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


api_study_tree_router = APIRouter(prefix="/api/v1", tags=["Study Tree RPG"])
api_study_tree_router.include_router(_study_tree_base_router)

api_study_tree_compat_router = APIRouter(prefix="/api", tags=["Study Tree RPG (Compat)"])
api_study_tree_compat_router.include_router(_study_tree_base_router)
