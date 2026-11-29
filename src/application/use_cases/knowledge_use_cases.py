"""Casos de uso para gerenciamento de materiais didáticos locais vinculados a Nós."""

from uuid import UUID

from src.application.dto.knowledge_dto import (
    CreateKnowledgeSourceRequest,
    KnowledgeSourceResponse,
)
from src.application.ports.repositories import (
    IKnowledgeSourceRepository,
    IStudyMapRepository,
    IStudyNodeRepository,
)
from src.domain.entities import KnowledgeSource
from src.domain.exceptions import (
    EmptyKnowledgeContentError,
    KnowledgeSourceNotFoundError,
    ResourceOwnershipError,
    StudyMapNotFoundError,
    StudyNodeNotFoundError,
)


def _to_response(source: KnowledgeSource) -> KnowledgeSourceResponse:
    return KnowledgeSourceResponse(
        id=source.id,
        node_id=source.node_id,
        title=source.title,
        content_type=source.content_type,
        char_count=source.char_count,
        raw_text=source.raw_text,
        created_at=source.created_at.isoformat(),
    )


class IngestKnowledgeSourceUseCase:
    """Cria e armazena localmente material didático ancorado a um Nó da Árvore."""

    def __init__(
        self,
        knowledge_repo: IKnowledgeSourceRepository,
        node_repo: IStudyNodeRepository,
        map_repo: IStudyMapRepository,
    ) -> None:
        self._knowledge_repo = knowledge_repo
        self._node_repo = node_repo
        self._map_repo = map_repo

    def execute(
        self,
        user_id: UUID,
        request: CreateKnowledgeSourceRequest,
    ) -> KnowledgeSourceResponse:
        """Valida propriedade do nó e salva o material sem qualquer fragmentação por IA."""
        node = self._node_repo.get_by_id(request.node_id)
        if node is None:
            raise StudyNodeNotFoundError(f"Nó '{request.node_id}' não encontrado.")

        study_map = self._map_repo.get_by_id(node.map_id)
        if study_map is None:
            raise StudyMapNotFoundError("Mapa de estudos do nó não encontrado.")
        if study_map.owner_id != user_id:
            raise ResourceOwnershipError(
                "Sem permissão para adicionar materiais a este nó de estudo."
            )

        cleaned_content = (request.content or "").strip()
        if not cleaned_content:
            raise EmptyKnowledgeContentError("O conteúdo do material não pode ser vazio.")

        source = KnowledgeSource(
            owner_id=user_id,
            node_id=node.id,
            title=request.title,
            content_type=(request.content_type or "TEXT").strip().upper(),
            char_count=len(cleaned_content),
            raw_text=cleaned_content,
        )
        saved = self._knowledge_repo.save(source)
        return _to_response(saved)


class GetNodeKnowledgeSourcesUseCase:
    """Lista materiais de estudo pertencentes a um Nó específico."""

    def __init__(
        self,
        knowledge_repo: IKnowledgeSourceRepository,
        node_repo: IStudyNodeRepository,
        map_repo: IStudyMapRepository,
    ) -> None:
        self._knowledge_repo = knowledge_repo
        self._node_repo = node_repo
        self._map_repo = map_repo

    def execute(self, user_id: UUID, node_id: UUID) -> list[KnowledgeSourceResponse]:
        """Retorna os materiais de um nó verificando propriedade/acesso ao mapa."""
        node = self._node_repo.get_by_id(node_id)
        if node is None:
            raise StudyNodeNotFoundError(f"Nó '{node_id}' não encontrado.")

        study_map = self._map_repo.get_by_id(node.map_id)
        if study_map is None:
            raise StudyMapNotFoundError("Mapa de estudos não encontrado.")
        if not study_map.is_public and study_map.owner_id != user_id:
            raise ResourceOwnershipError("Sem permissão para acessar materiais deste nó.")

        sources = self._knowledge_repo.list_by_node(node_id)
        return [_to_response(src) for src in sources]


class DeleteKnowledgeSourceUseCase:
    """Exclui um material didático garantindo posse exclusiva."""

    def __init__(self, knowledge_repo: IKnowledgeSourceRepository) -> None:
        self._knowledge_repo = knowledge_repo

    def execute(self, user_id: UUID, source_id: UUID) -> None:
        """Remove a fonte de conhecimento após verificar propriedade."""
        source = self._knowledge_repo.get_by_id(source_id)
        if source is None:
            raise KnowledgeSourceNotFoundError("Material de estudo não encontrado.")
        if source.owner_id != user_id:
            raise ResourceOwnershipError("Você não tem permissão para excluir este material.")
        self._knowledge_repo.delete(source_id)
