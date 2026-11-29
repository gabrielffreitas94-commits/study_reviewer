"""Serviços de domínio puros do Study Reviewer (Clean Architecture - Camada 1)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from src.domain.entities import (
    Flashcard,
    ReviewAuditLog,
    StudyEdge,
    UserQuestionProgress,
)
from src.domain.exceptions import (
    CrossMapEdgeError,
    CyclicDependencyError,
    DomainValidationError,
    SelfReferencingEdgeError,
)
from src.domain.fsrs import (
    RATING_AGAIN,
    FSRSConfig,
    FSRSSchedulerService,
    FSRSState,
)


@dataclass(slots=True, frozen=True)
class CollectionPerformance:
    """Métrica agregada de desempenho FSRS em um baralho ou mapa histórico."""

    collection_name: str
    total_reviews: int
    passed_reviews: int
    retention_rate: float


@dataclass(slots=True, frozen=True)
class MatureDataPoint:
    """Ponto de dado na linha do tempo de itens consolidados em Retenção Madura (>= 21d)."""

    date: date
    mature_count: int


@dataclass(slots=True, frozen=True)
class ComputedStudyStatistics:
    """Estatísticas consolidadas FSRS calculadas pelo serviço de domínio."""

    total_reviews_count: int
    true_retention_rate: float
    mature_items_count: int
    young_items_count: int
    new_items_count: int
    flashcards_mature_count: int
    questions_mature_count: int
    active_days_count: int
    srs_distribution: dict[int, int]
    forecast_next_7_days: dict[date, int]
    collection_performances: list[CollectionPerformance]
    mature_evolution_timeline: list[MatureDataPoint]


class StudyStatisticsCalculatorService:
    """Serviço puro de domínio para consolidação e cálculo de métricas FSRS unificadas."""

    @classmethod
    def compute_metrics(
        cls,
        logs: list[ReviewAuditLog],
        progresses: list[UserQuestionProgress],
        flashcards: list[Flashcard] | None = None,
        reference_date: date | None = None,
    ) -> ComputedStudyStatistics:
        """Calcula KPIs FSRS unificados (Flashcards + Perguntas Abertas)."""
        active_logs = [log for log in logs if not log.is_undone]
        total_reviews = len(active_logs)

        review_phase_logs = [log for log in active_logs if log.state_before == "REVIEW"]
        retention_pool = review_phase_logs if review_phase_logs else active_logs
        passed_in_pool = sum(1 for log in retention_pool if log.rating != RATING_AGAIN)
        true_retention_rate = (
            round((passed_in_pool / len(retention_pool)) * 100, 2) if retention_pool else 0.0
        )

        cards = [fc for fc in (flashcards or []) if not fc.is_suspended]
        today = reference_date or date.today()

        srs_distribution: dict[int, int] = {i: 0 for i in range(7)}
        mature_q = 0
        young_items = 0
        new_items = 0
        forecast_next_7_days: dict[date, int] = {today + timedelta(days=i): 0 for i in range(7)}

        for p in progresses:
            lvl = p.current_level
            srs_distribution[lvl] += 1
            if p.state == "NEW" or p.stability <= 0.0:
                new_items += 1
            elif p.stability >= 21.0:
                mature_q += 1
            else:
                young_items += 1
            due_d = p.due_at.date()
            if due_d in forecast_next_7_days:
                forecast_next_7_days[due_d] += 1

        mature_fc = 0
        for fc in cards:
            lvl = fc.mastery_level
            srs_distribution[lvl] += 1
            if fc.state == "NEW" or fc.stability <= 0.0:
                new_items += 1
            elif fc.stability >= 21.0:
                mature_fc += 1
            else:
                young_items += 1
            due_d = fc.due_at.date()
            if due_d in forecast_next_7_days:
                forecast_next_7_days[due_d] += 1

        active_days = len({log.review_date for log in active_logs})
        collection_performances = cls.compute_collection_performances(active_logs)
        mature_timeline = cls.compute_mature_timeline(active_logs)

        return ComputedStudyStatistics(
            total_reviews_count=total_reviews,
            true_retention_rate=true_retention_rate,
            mature_items_count=mature_q + mature_fc,
            young_items_count=young_items,
            new_items_count=new_items,
            flashcards_mature_count=mature_fc,
            questions_mature_count=mature_q,
            active_days_count=active_days,
            srs_distribution=srs_distribution,
            forecast_next_7_days=forecast_next_7_days,
            collection_performances=collection_performances,
            mature_evolution_timeline=mature_timeline,
        )

    @classmethod
    def compute_collection_performances(
        cls, logs: list[ReviewAuditLog]
    ) -> list[CollectionPerformance]:
        """Agrupa e calcula a taxa de retenção FSRS por baralho ou mapa histórico."""
        collections: dict[str, list[int]] = {}
        for log in logs:
            if log.is_undone:
                continue
            name = log.historical_collection_name
            if name not in collections:
                collections[name] = [0, 0]
            collections[name][0] += 1
            if log.rating != RATING_AGAIN:
                collections[name][1] += 1

        performances: list[CollectionPerformance] = []
        for name, (total, passed) in sorted(collections.items()):
            rate = round((passed / total) * 100, 2) if total > 0 else 0.0
            performances.append(
                CollectionPerformance(
                    collection_name=name,
                    total_reviews=total,
                    passed_reviews=passed,
                    retention_rate=rate,
                )
            )
        return performances

    @classmethod
    def compute_mature_timeline(cls, logs: list[ReviewAuditLog]) -> list[MatureDataPoint]:
        """Calcula a evolução cronológica líquida de itens em Retenção Madura (S >= 21 dias)."""
        active_logs = [log for log in logs if not log.is_undone]
        if not active_logs:
            return []

        sorted_logs = sorted(active_logs, key=lambda item: (item.review_date, item.id))
        timeline_by_date: dict[date, int] = {}
        mature_items: set[tuple[str, UUID]] = set()

        for log in sorted_logs:
            target_id = log.flashcard_id if log.item_type == "FLASHCARD" else log.question_id
            if target_id is not None:
                key = (log.item_type, target_id)
                if log.stability_after >= 21.0:
                    mature_items.add(key)
                elif key in mature_items:
                    mature_items.remove(key)
            timeline_by_date[log.review_date] = len(mature_items)

        return [
            MatureDataPoint(date=d, mature_count=count)
            for d, count in sorted(timeline_by_date.items())
        ]


class DocumentTextExtractorService:
    """Serviço de domínio para extração textual local a partir de arquivos em múltiplos formatos."""

    MAX_FILE_SIZE_BYTES: int = 15 * 1024 * 1024

    @classmethod
    def extract_text(
        cls,
        file_bytes: bytes,
        filename: str,
        mime_type: str | None = None,
    ) -> str:
        """Extrai texto normalizado de arquivos PDF, DOCX, TXT ou MD."""
        if not file_bytes:
            raise DomainValidationError("O arquivo enviado está vazio (0 bytes).")

        if len(file_bytes) > cls.MAX_FILE_SIZE_BYTES:
            raise DomainValidationError("Arquivo excede o limite máximo de 15MB.")

        lower_name = filename.lower().strip()
        if lower_name.endswith(".pdf") or mime_type == "application/pdf":
            return cls._extract_from_pdf(file_bytes)
        if lower_name.endswith(".docx") or (
            mime_type
            and mime_type
            == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ):
            return cls._extract_from_docx(file_bytes)
        if lower_name.endswith((".txt", ".md", ".markdown", ".csv", ".json")) or (
            mime_type and mime_type.startswith("text/")
        ):
            return cls._extract_from_plain_text(file_bytes)

        raise DomainValidationError(
            f"Formato de arquivo não suportado: '{filename}'. "
            "Formatos permitidos: PDF (.pdf), Word (.docx), Texto (.txt, .md)."
        )

    @classmethod
    def _extract_from_pdf(cls, file_bytes: bytes) -> str:
        try:
            import io

            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(file_bytes))
            if reader.is_encrypted:
                raise DomainValidationError(
                    "Não é possível processar PDFs protegidos por senha ou criptografados."
                )

            extracted_pages: list[str] = []
            for page in reader.pages:
                text = page.extract_text()
                if text and text.strip():
                    extracted_pages.append(text.strip())

            full_text = "\n\n".join(extracted_pages).strip()
            if not full_text:
                raise DomainValidationError(
                    "O arquivo PDF não contém camada de texto selecionável "
                    "(pode ser um documento escaneado/imagem)."
                )
            return full_text
        except DomainValidationError:
            raise
        except Exception as exc:
            raise DomainValidationError(f"Falha ao processar o arquivo PDF: {exc}") from exc

    @classmethod
    def _extract_from_docx(cls, file_bytes: bytes) -> str:
        try:
            import io

            import docx

            doc = docx.Document(io.BytesIO(file_bytes))
            paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
            full_text = "\n\n".join(paragraphs).strip()
            if not full_text:
                raise DomainValidationError("O documento Word (.docx) não contém texto.")
            return full_text
        except DomainValidationError:
            raise
        except Exception as exc:
            raise DomainValidationError(
                f"Falha ao processar o arquivo Word (.docx): {exc}"
            ) from exc

    @classmethod
    def _extract_from_plain_text(cls, file_bytes: bytes) -> str:
        try:
            try:
                text = file_bytes.decode("utf-8")
            except UnicodeDecodeError:
                text = file_bytes.decode("latin-1")
        except Exception as exc:
            raise DomainValidationError(
                f"Falha na decodificação de texto do arquivo: {exc}"
            ) from exc
        clean = text.strip()
        if not clean:
            raise DomainValidationError("O arquivo de texto está vazio.")
        return clean


# --- Árvore de Estudos RPG & Grafo de Aprendizado ---


class DAGValidatorService:
    """Validador para garantir que o grafo de estudos permaneça Acíclico Dirigido (DAG)."""

    @classmethod
    def validate_new_edge(
        cls,
        existing_edges: Sequence[StudyEdge],
        map_id: UUID,
        source_node_id: UUID,
        target_node_id: UUID,
    ) -> bool:
        """Verifica se a adição da aresta source -> target é permitida e não gera ciclos."""
        if source_node_id == target_node_id:
            raise SelfReferencingEdgeError("Um nó não pode ter dependência de si mesmo.")

        for edge in existing_edges:
            if edge.map_id != map_id:
                raise CrossMapEdgeError("Arestas só podem conectar nós pertencentes ao mesmo mapa.")

        adj: dict[UUID, list[UUID]] = {}
        for edge in existing_edges:
            if edge.source_node_id not in adj:
                adj[edge.source_node_id] = []
            adj[edge.source_node_id].append(edge.target_node_id)

        visited: set[UUID] = set()
        queue = [target_node_id]

        while queue:
            curr = queue.pop()
            if curr == source_node_id:
                raise CyclicDependencyError("Aresta gera dependência cíclica no grafo de estudos.")
            if curr not in visited:
                visited.add(curr)
                queue.extend(adj.get(curr, []))

        return True


class StudyTreeProgressionService:
    """Motor de cálculo de nível e regras de desbloqueio para a Árvore de Estudos RPG."""

    @classmethod
    def calculate_node_level(
        cls,
        question_srs_levels: Sequence[int],
        sub_nodes_levels: Sequence[int] | None = None,
    ) -> int:
        """Calcula o nível efetivo de um nó (0 a 6) a partir dos níveis derivados FSRS."""
        if question_srs_levels:
            return min(question_srs_levels)
        if sub_nodes_levels:
            return min(sub_nodes_levels)
        return 0

    @classmethod
    def evaluate_unlock_status(
        cls,
        incoming_edges: Sequence[StudyEdge],
        prerequisites_levels: dict[UUID, int],
    ) -> bool:
        """Determina se o nó está desbloqueado para estudo."""
        if not incoming_edges:
            return True

        for edge in incoming_edges:
            parent_level = prerequisites_levels.get(edge.source_node_id, 0)
            if parent_level < edge.required_level:
                return False

        return True


__all__ = [
    "CollectionPerformance",
    "ComputedStudyStatistics",
    "DAGValidatorService",
    "DocumentTextExtractorService",
    "FSRSConfig",
    "FSRSSchedulerService",
    "FSRSState",
    "MatureDataPoint",
    "StudyStatisticsCalculatorService",
    "StudyTreeProgressionService",
]
