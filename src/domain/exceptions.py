"""Exceções de domínio do Study Reviewer (Clean Architecture - Camada 1).

Exceções puras de Python sem dependências externas.
"""


class DomainException(Exception):
    """Exceção base para todas as violações de regras do domínio."""


class DomainValidationError(DomainException):
    """Violação de invariantes de dados ou regras de formatação das entidades."""


class InvalidEmailError(DomainValidationError):
    """Formato de endereço de e-mail inválido segundo o padrão RFC 5322."""


class InvalidGoogleSubError(DomainValidationError):
    """Identificador Google sub nulo, vazio ou inválido."""


class EntityNotFoundError(DomainException):
    """Entidade não encontrada para o identificador fornecido."""


class DuplicateEntityError(DomainException):
    """Tentativa de cadastrar uma entidade com nome ou identificador duplicado no mesmo escopo."""


class UnauthorizedError(DomainException):
    """Tentativa de operação sem autenticação válida ou com sessão expirada."""


class ResourceOwnershipError(DomainException):
    """Tentativa de acesso, edição ou exclusão de recurso pertencente a outro usuário (IDOR)."""


class InvalidSessionTokenError(DomainException):
    """Token de sessão com formato inválido, assinatura violada ou decifração corrompida."""


class MediaValidationError(DomainValidationError):
    """Arquivo de mídia (imagem, áudio ou pacote .apkg) inválido ou excedendo limites."""


class DeckNotFoundError(EntityNotFoundError):
    """Baralho de flashcards não encontrado para o identificador fornecido."""


class FlashcardNotFoundError(EntityNotFoundError):
    """Flashcard não encontrado para o identificador fornecido."""


class NoReviewToUndoError(DomainException):
    """Nenhuma revisão elegível encontrada para desfazer na sessão atual."""


class QuestionNotFoundError(EntityNotFoundError):
    """Pergunta aberta não encontrada para o identificador fornecido."""


class QuestionNotDueError(DomainException):
    """Tentativa de revisar pergunta com agendamento futuro (anti-exploit temporal)."""


class InvalidPromptError(DomainValidationError):
    """Enunciado de pergunta vazio ou ultrapassando 10.000 caracteres."""


class InvalidExpectedAnswerError(DomainValidationError):
    """Gabarito de pergunta vazio ou ultrapassando 10.000 caracteres."""


class KnowledgeSourceNotFoundError(EntityNotFoundError):
    """Fonte de conhecimento não encontrada para o identificador fornecido."""


class EmptyKnowledgeContentError(DomainValidationError):
    """Conteúdo textual de conhecimento vazio ou insuficiente."""


# --- Árvore de Estudos RPG & Grafo de Aprendizado ---


class StudyMapNotFoundError(EntityNotFoundError):
    """Mapa de estudos não encontrado para o identificador fornecido."""


class StudyNodeNotFoundError(EntityNotFoundError):
    """Nó da árvore de estudos não encontrado para o identificador fornecido."""


class StudyEdgeNotFoundError(EntityNotFoundError):
    """Aresta da árvore de estudos não encontrada para o identificador fornecido."""


class CyclicDependencyError(DomainValidationError):
    """Tentativa de criar dependência que geraria ciclo no grafo acíclico dirigido (DAG)."""


class SelfReferencingEdgeError(DomainValidationError):
    """Tentativa de criar aresta onde a origem e o destino são o mesmo nó."""


class CrossMapEdgeError(DomainValidationError):
    """Tentativa de conectar nós pertencentes a mapas de estudo distintos."""
