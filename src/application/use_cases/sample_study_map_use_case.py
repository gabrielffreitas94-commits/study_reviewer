"""Caso de uso para gerar Árvore RPG e Baralho de Flashcards modelo (Matemática)."""

from datetime import UTC, datetime
from uuid import UUID

from src.application.ports.repositories import (
    IClockService,
    IDeckRepository,
    IFlashcardRepository,
    IKnowledgeSourceRepository,
    IQuestionProgressRepository,
    IQuestionRepository,
    IStudyEdgeRepository,
    IStudyMapRepository,
    IStudyNodeRepository,
)
from src.domain.entities import (
    Deck,
    Flashcard,
    KnowledgeSource,
    Question,
    StudyEdge,
    StudyMap,
    StudyNode,
)


class CreateSampleMathStudyMapUseCase:
    """Cria uma trilha modelo de Matemática (Árvore RPG + Baralho FSRS de Flashcards)."""

    def __init__(
        self,
        map_repo: IStudyMapRepository,
        node_repo: IStudyNodeRepository,
        edge_repo: IStudyEdgeRepository,
        source_repo: IKnowledgeSourceRepository,
        question_repo: IQuestionRepository,
        progress_repo: IQuestionProgressRepository,
        deck_repo: IDeckRepository | None = None,
        flashcard_repo: IFlashcardRepository | None = None,
        clock_service: IClockService | None = None,
    ) -> None:
        self.map_repo = map_repo
        self.node_repo = node_repo
        self.edge_repo = edge_repo
        self.source_repo = source_repo
        self.question_repo = question_repo
        self.progress_repo = progress_repo
        self.deck_repo = deck_repo
        self.flashcard_repo = flashcard_repo
        self.clock_service = clock_service

    def execute(self, user_id: UUID) -> StudyMap:
        """Popula uma árvore didática completa e um baralho modelo sem duplicações."""
        now = self.clock_service.now() if self.clock_service is not None else datetime.now(UTC)

        study_map = self.map_repo.save(
            StudyMap(
                owner_id=user_id,
                title="Matemática Aplicada & Computacional",
                description=(
                    "Trilha estruturada em grafo RPG cobrindo Álgebra Linear, "
                    "Cálculo Diferencial, Simulação de Monte Carlo e Otimização."
                ),
                is_public=False,
            )
        )

        # Nós posicionados em grafo acíclico dirigido (DAG)
        node_calc = self.node_repo.save(
            StudyNode(
                map_id=study_map.id,
                title="Cálculo Diferencial & Gradientes",
                description="Derivadas parciais, Jacobiano e regra da cadeia multivariada.",
                pos_x=180.0,
                pos_y=160.0,
                icon="scroll",
                theory_content=(
                    "# Cálculo Diferencial & Gradientes\n\n"
                    "O vetor gradiente $\\nabla f(x)$ aponta na direção de maior taxa de "
                    "crescimento escalar da função.\n\n"
                    "- **Regra da Cadeia:** permite compor taxas de variação.\n"
                    "- **Ponto Crítico:** ocorre quando $\\nabla f(x^*) = \\vec{0}$."
                ),
            )
        )
        node_linalg = self.node_repo.save(
            StudyNode(
                map_id=study_map.id,
                title="Álgebra Linear & Autovalores",
                description="Transformações lineares, SVD e diagonalização espectral.",
                pos_x=480.0,
                pos_y=160.0,
                icon="sword",
                theory_content=(
                    "# Álgebra Linear Computacional\n\n"
                    "Para uma matriz quadrada $A$, um autovetor não-nulo $v$ satisfaz "
                    "$Av = \\lambda v$.\n\n"
                    "A decomposição **SVD** ($A = U \\Sigma V^T$) generaliza a fatoração "
                    "espectral para matrizes retangulares."
                ),
            )
        )
        node_prob = self.node_repo.save(
            StudyNode(
                map_id=study_map.id,
                title="Simulação Estocástica & Bayes",
                description="Distribuições de probabilidade, Monte Carlo e inferência bayesiana.",
                pos_x=330.0,
                pos_y=360.0,
                icon="flask",
                theory_content=(
                    "# Teorema de Bayes & Monte Carlo\n\n"
                    "$$P(H \\mid E) = \\frac{P(E \\mid H) \\cdot P(H)}{P(E)}$$\n\n"
                    "Métodos de Monte Carlo estimam integrais e esperanças via amostragem "
                    "independente e Lei dos Grandes Números."
                ),
            )
        )
        node_opt = self.node_repo.save(
            StudyNode(
                map_id=study_map.id,
                title="Otimização Convexa & Descida",
                description="Hessiana, convexidade e passos de gradiente descendente.",
                pos_x=330.0,
                pos_y=550.0,
                icon="crown",
                theory_content=(
                    "# Otimização Convexa\n\n"
                    "Em funções estritamente convexas ($\\nabla^2 f(x) \\succ 0$), "
                    "todo mínimo local é automaticamente o **mínimo global**."
                ),
            )
        )

        # Pré-requisitos do DAG
        edges = [
            StudyEdge(
                map_id=study_map.id,
                source_node_id=node_calc.id,
                target_node_id=node_prob.id,
                required_level=1,
            ),
            StudyEdge(
                map_id=study_map.id,
                source_node_id=node_linalg.id,
                target_node_id=node_prob.id,
                required_level=1,
            ),
            StudyEdge(
                map_id=study_map.id,
                source_node_id=node_prob.id,
                target_node_id=node_opt.id,
                required_level=1,
            ),
        ]
        for edge in edges:
            self.edge_repo.save(edge)

        # Materiais didáticos locais por nó
        samples_materials = [
            (
                node_calc.id,
                "Notas sobre Gradiente e Direção de Subida",
                "O gradiente é ortogonal às curvas de nível e indica a inclinação máxima.",
            ),
            (
                node_linalg.id,
                "Guia Rápido de Autovalores e SVD",
                "Autovalores dominantes controlam a estabilidade assintótica de sistemas lineares.",
            ),
            (
                node_prob.id,
                "Resumo de Inferência Bayesiana",
                "A distribuição a posteriori combina a verossimilhança dos dados com o prior.",
            ),
        ]
        for n_id, title, content in samples_materials:
            self.source_repo.save(
                KnowledgeSource(
                    owner_id=user_id,
                    node_id=n_id,
                    title=title,
                    content_type="TEXT",
                    char_count=len(content),
                    raw_text=content,
                )
            )

        # Perguntas Abertas FSRS por nó
        sample_questions = [
            (
                node_calc.id,
                "O que representa geometricamente o vetor gradiente de uma função diferenciável?",
                "Representa a direção de maior taxa de crescimento da função em um ponto "
                "e é ortogonal às curvas de nível.",
            ),
            (
                node_linalg.id,
                "Por que a decomposição SVD é aplicável a qualquer matriz retangular?",
                "Porque fatora qualquer matriz M x N em U (ortogonal), Sigma (valores "
                "singulares não negativos) e V^T (ortogonal), sem exigir que seja quadrada.",
            ),
            (
                node_prob.id,
                "Como a Lei Forte dos Grandes Números fundamenta o método de Monte Carlo?",
                "Garante que a média amostral de realizações i.i.d. converge quase "
                "certamente para o valor esperado teórico à medida que N cresce.",
            ),
            (
                node_opt.id,
                "Qual propriedade da matriz Hessiana assegura que uma função é convexa?",
                "A matriz Hessiana deve ser semidefinida positiva em todo o domínio convexo.",
            ),
        ]
        created_q_ids: list[UUID] = []
        for n_id, prompt, answer in sample_questions:
            q = Question(
                owner_id=user_id,
                node_id=n_id,
                prompt=prompt,
                expected_answer=answer,
                created_at=now.date(),
            )
            self.question_repo.save(q)
            created_q_ids.append(q.id)

        self.progress_repo.initialize_progress_for_questions(
            user_id=user_id,
            question_ids=created_q_ids,
            initial_due=now,
        )

        # Baralho hierárquico e Flashcards FSRS de exemplo
        if self.deck_repo is not None and self.flashcard_repo is not None:
            self._seed_sample_decks(user_id=user_id, now=now)

        return study_map

    def _seed_sample_decks(self, user_id: UUID, now: datetime) -> None:
        if self.deck_repo is None or self.flashcard_repo is None:
            return
        if self.deck_repo.exists_sibling_by_name(user_id, None, "Matemática Aplicada"):
            return

        root_deck = self.deck_repo.save(
            Deck(
                owner_id=user_id,
                name="Matemática Aplicada",
                description="Baralho modelo com cartões FSRS de Cálculo e Álgebra.",
            )
        )
        sub_deck = self.deck_repo.save(
            Deck(
                owner_id=user_id,
                name="Cálculo & Álgebra",
                parent_id=root_deck.id,
                description="Fórmulas essenciais e definições fundamentais.",
            )
        )

        cards = [
            Flashcard(
                deck_id=root_deck.id,
                owner_id=user_id,
                front_text=r"Definição de **Autovalor** ($\lambda$) e **Autovetor** ($v$)",
                back_text=r"$A v = \lambda v$, com $v \neq \vec{0}$.",
                tags=("algebra-linear", "exemplo"),
                due_at=now,
            ),
            Flashcard(
                deck_id=sub_deck.id,
                owner_id=user_id,
                front_text="Fórmula do **Teorema de Bayes**",
                back_text=r"$$P(A \mid B) = \frac{P(B \mid A) P(A)}{P(B)}$$",
                tags=("probabilidade", "exemplo"),
                due_at=now,
            ),
        ]
        self.flashcard_repo.save_all(cards)
