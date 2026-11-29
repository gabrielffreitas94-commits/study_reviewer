"""Controladores Web SSR das Árvores RPG (Canvas e Grimório do Nó)."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from src.adapters.persistence.repositories import (
    SqlAlchemyKnowledgeSourceRepository,
    SqlAlchemyQuestionProgressRepository,
    SqlAlchemyQuestionRepository,
    SqlAlchemyStudyEdgeRepository,
    SqlAlchemyStudyMapRepository,
    SqlAlchemyStudyNodeRepository,
)
from src.adapters.web.templating import get_nav_badges, templates
from src.application.use_cases.study_tree_use_cases import GetNodeStudyHubUseCase
from src.domain.entities import User
from src.domain.services import StudyTreeProgressionService
from src.infrastructure.clock import system_clock
from src.infrastructure.database import get_db
from src.infrastructure.security.dependencies import get_current_user

web_study_tree_router = APIRouter()


@web_study_tree_router.get("/study-maps", response_class=HTMLResponse)
def study_maps_list_page(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Lista todas as Árvores de Estudos raiz do estudante."""
    map_repo = SqlAlchemyStudyMapRepository(db)
    node_repo = SqlAlchemyStudyNodeRepository(db)
    maps = map_repo.list_by_owner(current_user.id)

    root_maps_data = [
        {
            "id": str(m.id),
            "title": m.title,
            "description": m.description or "",
            "is_public": m.is_public,
            "nodes_count": len(node_repo.list_by_map(m.id)),
            "created_at": m.created_at.strftime("%d/%m/%Y"),
        }
        for m in maps
        if m.parent_node_id is None
    ]
    badges = get_nav_badges(db, current_user.id)

    return templates.TemplateResponse(
        request=request,
        name="study_tree/maps_list.html",
        context={
            "current_user": current_user,
            "user": current_user,
            "maps": root_maps_data,
            "active_tab": "codice",
            **badges,
        },
    )


@web_study_tree_router.get("/study-maps/{map_id}/canvas", response_class=HTMLResponse)
def study_tree_canvas_page(
    request: Request,
    map_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Renderiza o Canvas Interativo Dark RPG da Árvore de Habilidades."""
    map_repo = SqlAlchemyStudyMapRepository(db)
    node_repo = SqlAlchemyStudyNodeRepository(db)
    study_map = map_repo.get_by_id(map_id)
    if study_map is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Árvore de estudo não encontrada."
        )
    if not study_map.is_public and study_map.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão para visualizar."
        )

    parent_map_id: str | None = None
    parent_node_title: str | None = None
    if study_map.parent_node_id:
        p_node = node_repo.get_by_id(study_map.parent_node_id)
        if p_node:
            parent_map_id = str(p_node.map_id)
            parent_node_title = p_node.title

    badges = get_nav_badges(db, current_user.id)
    return templates.TemplateResponse(
        request=request,
        name="study_tree/canvas.html",
        context={
            "current_user": current_user,
            "user": current_user,
            "map": {
                "id": str(study_map.id),
                "title": study_map.title,
                "description": study_map.description or "",
                "is_public": study_map.is_public,
                "is_submap": study_map.is_submap,
                "parent_map_id": parent_map_id,
                "parent_node_title": parent_node_title,
                "is_owner": study_map.owner_id == current_user.id,
            },
            "active_tab": "codice",
            **badges,
        },
    )


@web_study_tree_router.get("/study-maps/{map_id}/nodes/{node_id}", response_class=HTMLResponse)
def node_study_grimoire_page(
    request: Request,
    map_id: UUID,
    node_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Renderiza o Grimório dedicado do Nó (Tomo, Materiais e Desafios FSRS)."""
    map_repo = SqlAlchemyStudyMapRepository(db)
    node_repo = SqlAlchemyStudyNodeRepository(db)
    edge_repo = SqlAlchemyStudyEdgeRepository(db)
    q_repo = SqlAlchemyQuestionRepository(db)
    prog_repo = SqlAlchemyQuestionProgressRepository(db)
    k_repo = SqlAlchemyKnowledgeSourceRepository(db)

    study_map = map_repo.get_by_id(map_id)
    if study_map is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Árvore de estudo não encontrada."
        )
    if not study_map.is_public and study_map.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão para visualizar."
        )

    node = node_repo.get_by_id(node_id)
    if node is None or node.map_id != map_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Nó de estudo não encontrado."
        )

    hub = GetNodeStudyHubUseCase(
        map_repo=map_repo,
        node_repo=node_repo,
        progress_repo=prog_repo,
        question_repo=q_repo,
        knowledge_repo=k_repo,
        clock_service=system_clock,
    ).execute(map_id=map_id, user_id=current_user.id, node_id=node_id)

    all_map_nodes = node_repo.list_by_map(map_id)
    all_edges = edge_repo.list_by_map(map_id)
    incoming_edges = [e for e in all_edges if e.target_node_id == node_id]
    prereq_titles: list[str] = []
    node_levels: dict[UUID, int] = {}
    for n in all_map_nodes:
        qs = q_repo.list_by_node(n.id)
        q_ids = [q.id for q in qs]
        p_map = prog_repo.get_by_questions(current_user.id, q_ids)
        lvls = [p_map[qid].current_level if qid in p_map else 0 for qid in q_ids]
        node_levels[n.id] = StudyTreeProgressionService.calculate_node_level(lvls)
        if any(e.source_node_id == n.id for e in incoming_edges):
            prereq_titles.append(n.title)

    is_unlocked = StudyTreeProgressionService.evaluate_unlock_status(incoming_edges, node_levels)
    incoming_requirements: list[dict[str, object]] = []
    for edge in incoming_edges:
        parent_node = next((n for n in all_map_nodes if n.id == edge.source_node_id), None)
        parent_lvl = node_levels.get(edge.source_node_id, 0)
        parent_title = parent_node.title if parent_node else "Nó Ancestral"
        incoming_requirements.append(
            {
                "title": parent_title,
                "required_level": edge.required_level,
                "current_level": parent_lvl,
                "satisfied": parent_lvl >= edge.required_level,
            }
        )

    mastered_count = 0
    for q_item in hub.all_questions:
        lvl_val = q_item.get("current_level")
        if isinstance(lvl_val, int) and lvl_val >= 1:
            mastered_count += 1
    total_questions = len(hub.all_questions)
    progress_percent = (
        round((mastered_count / total_questions) * 100, 1) if total_questions > 0 else 0.0
    )
    badges = get_nav_badges(db, current_user.id)

    return templates.TemplateResponse(
        request=request,
        name="study_tree/node_grimoire.html",
        context={
            "current_user": current_user,
            "user": current_user,
            "map": {
                "id": str(study_map.id),
                "title": study_map.title,
                "description": study_map.description or "",
                "is_public": study_map.is_public,
                "is_owner": study_map.owner_id == current_user.id,
            },
            "node": {
                "id": str(node.id),
                "map_id": str(node.map_id),
                "title": node.title,
                "description": node.description or "",
                "icon": node.icon,
                "theory_content": node.theory_content,
                "effective_level": hub.node.effective_level,
                "is_unlocked": is_unlocked,
                "overdue_questions_count": hub.node.overdue_questions_count,
                "prereq_titles": prereq_titles,
                "incoming_requirements": incoming_requirements,
                "mastered_questions_count": mastered_count,
                "total_questions_count": total_questions,
                "progress_percent": progress_percent,
            },
            "materials": hub.materials,
            "questions": hub.all_questions,
            "due_questions": hub.due_questions,
            "active_tab": "codice",
            **badges,
        },
    )
