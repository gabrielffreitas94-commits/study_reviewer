"""Motor de Repetição Espaçada FSRS-4.5 (Anki 23.10+) em Python puro (Camada 1 - Domínio)."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from src.domain.exceptions import DomainValidationError

# Pesos oficiais padrão do FSRS-4.5 (17 parâmetros)
DEFAULT_FSRS_WEIGHTS: tuple[float, ...] = (
    0.4872,
    1.4003,
    3.7145,
    13.8206,
    5.1618,
    1.2298,
    0.8975,
    0.031,
    1.6474,
    0.1367,
    1.0461,
    2.1072,
    0.0793,
    0.3246,
    1.587,
    0.2272,
    2.8755,
)

FSRS_DECAY: float = -0.5
FSRS_FACTOR: float = 19.0 / 81.0

VALID_CARD_STATES: tuple[str, ...] = ("NEW", "LEARNING", "REVIEW", "RELEARNING")
RATING_AGAIN: int = 1
RATING_HARD: int = 2
RATING_GOOD: int = 3
RATING_EASY: int = 4
VALID_RATINGS: tuple[int, ...] = (RATING_AGAIN, RATING_HARD, RATING_GOOD, RATING_EASY)

RATING_NAMES: dict[int, str] = {
    RATING_AGAIN: "Errei",
    RATING_HARD: "Difícil",
    RATING_GOOD: "Bom",
    RATING_EASY: "Fácil",
}

DIFFICULTY_TO_RATING: dict[str, int] = {
    "AGAIN": RATING_AGAIN,
    "ERREI": RATING_AGAIN,
    "HARD": RATING_HARD,
    "DIFICIL": RATING_HARD,
    "DIFÍCIL": RATING_HARD,
    "GOOD": RATING_GOOD,
    "BOM": RATING_GOOD,
    "EASY": RATING_EASY,
    "FACIL": RATING_EASY,
    "FÁCIL": RATING_EASY,
}


def parse_steps(steps_str: str) -> tuple[int, ...]:
    """Converte string de passos em minutos (ex.: '1,10') em tupla validada de inteiros."""
    cleaned = steps_str.strip() if steps_str else ""
    if not cleaned:
        return ()
    parts: list[int] = []
    for raw in cleaned.split(","):
        token = raw.strip()
        if not token:
            continue
        try:
            val = int(token)
        except ValueError as exc:
            raise DomainValidationError(
                f"Passo de aprendizagem inválido: '{token}'. Use minutos inteiros positivos."
            ) from exc
        if val < 1 or val > 1440:
            raise DomainValidationError(
                "Cada passo de aprendizagem deve estar entre 1 e 1440 minutos."
            )
        parts.append(val)
    return tuple(parts)


@dataclass(slots=True, frozen=True)
class FSRSConfig:
    """Configurações de agendamento FSRS compatíveis com perfis de baralho do Anki."""

    desired_retention: float = 0.90
    learning_steps: tuple[int, ...] = (1, 10)
    relearning_steps: tuple[int, ...] = (10,)
    maximum_interval_days: int = 36500
    weights: tuple[float, ...] = DEFAULT_FSRS_WEIGHTS

    def __post_init__(self) -> None:
        if not (0.70 <= self.desired_retention <= 0.97):
            raise DomainValidationError("A retenção desejada (FSRS) deve estar entre 0.70 e 0.97.")
        if self.maximum_interval_days < 1:
            raise DomainValidationError("O intervalo máximo deve ser >= 1 dia.")
        if len(self.weights) != 17:
            raise DomainValidationError("FSRS-4.5 requer exatamente 17 pesos.")

    @classmethod
    def from_strings(
        cls,
        desired_retention: float = 0.90,
        learning_steps: str = "1,10",
        relearning_steps: str = "10",
        maximum_interval_days: int = 36500,
    ) -> "FSRSConfig":
        """Constrói FSRSConfig a partir de strings persistidas no baralho."""
        return cls(
            desired_retention=desired_retention,
            learning_steps=parse_steps(learning_steps),
            relearning_steps=parse_steps(relearning_steps),
            maximum_interval_days=maximum_interval_days,
        )


@dataclass(slots=True, frozen=True)
class FSRSState:
    """Estado de memória DSR e agendamento de um cartão ou questão no motor FSRS."""

    state: str = "NEW"
    stability: float = 0.0
    difficulty: float = 0.0
    due_at: datetime = datetime(2026, 1, 1, tzinfo=UTC)
    last_reviewed_at: datetime | None = None
    reps: int = 0
    lapses: int = 0
    step_index: int = 0

    def __post_init__(self) -> None:
        if self.state not in VALID_CARD_STATES:
            raise DomainValidationError(f"Estado FSRS inválido: '{self.state}'.")
        if self.stability < 0.0:
            raise DomainValidationError("Estabilidade FSRS não pode ser negativa.")
        if self.difficulty < 0.0 or self.difficulty > 10.0:
            raise DomainValidationError("Dificuldade FSRS deve estar entre 0 e 10.")
        if self.reps < 0 or self.lapses < 0 or self.step_index < 0:
            raise DomainValidationError("Contadores FSRS não podem ser negativos.")


def _ensure_utc(dt: datetime) -> datetime:
    """Normaliza datetime para UTC aware preservando datas legadas naive."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _clamp_difficulty(value: float) -> float:
    return max(1.0, min(10.0, value))


class FSRSSchedulerService:
    """Serviço puro de domínio implementando o algoritmo FSRS-4.5 do Anki."""

    @staticmethod
    def validate_rating(rating: int) -> int:
        """Valida que o rating pertence ao conjunto {1, 2, 3, 4}."""
        if rating not in VALID_RATINGS:
            raise DomainValidationError(
                f"Avaliação FSRS inválida: {rating}. Valores permitidos: 1 (Errei), "
                "2 (Difícil), 3 (Bom), 4 (Fácil)."
            )
        return rating

    @classmethod
    def parse_difficulty_label(cls, label: str) -> int:
        """Converte rótulo textual ('again'|'hard'|'good'|'easy') para rating 1..4."""
        normalized = label.strip().upper()
        if normalized not in DIFFICULTY_TO_RATING:
            raise DomainValidationError(f"Rótulo de dificuldade inválido: '{label}'.")
        return DIFFICULTY_TO_RATING[normalized]

    @staticmethod
    def retrievability(elapsed_days: float, stability: float) -> float:
        """Calcula a probabilidade estimada de recordação R(t, S) no FSRS-4.5."""
        if stability <= 0.0:
            return 0.0
        safe_elapsed = max(0.0, elapsed_days)
        return float((1.0 + FSRS_FACTOR * (safe_elapsed / stability)) ** FSRS_DECAY)

    @staticmethod
    def init_stability(rating: int, weights: tuple[float, ...] = DEFAULT_FSRS_WEIGHTS) -> float:
        """Calcula a estabilidade inicial S_0(G) após a primeira revisão."""
        return max(0.1, float(weights[rating - 1]))

    @staticmethod
    def init_difficulty(rating: int, weights: tuple[float, ...] = DEFAULT_FSRS_WEIGHTS) -> float:
        """Calcula a dificuldade inicial D_0(G) limitada em [1.0, 10.0]."""
        raw = weights[4] - weights[5] * (rating - 3)
        return _clamp_difficulty(raw)

    @classmethod
    def next_difficulty(
        cls,
        current_difficulty: float,
        rating: int,
        weights: tuple[float, ...] = DEFAULT_FSRS_WEIGHTS,
    ) -> float:
        """Atualiza a dificuldade D' com reversão à média rumo a D_0(4)."""
        d_delta = current_difficulty - weights[6] * (rating - 3)
        target_d0_easy = cls.init_difficulty(RATING_EASY, weights)
        reverted = weights[7] * target_d0_easy + (1.0 - weights[7]) * d_delta
        return _clamp_difficulty(reverted)

    @staticmethod
    def next_recall_stability(
        difficulty: float,
        stability: float,
        retrievability: float,
        rating: int,
        weights: tuple[float, ...] = DEFAULT_FSRS_WEIGHTS,
    ) -> float:
        """Calcula nova estabilidade S'_r após acerto (Hard, Good ou Easy)."""
        hard_penalty = weights[15] if rating == RATING_HARD else 1.0
        easy_bonus = weights[16] if rating == RATING_EASY else 1.0
        growth = (
            math.exp(weights[8])
            * (11.0 - difficulty)
            * float(max(0.1, stability) ** (-weights[9]))
            * (math.exp(weights[10] * (1.0 - retrievability)) - 1.0)
            * hard_penalty
            * easy_bonus
        )
        return float(max(0.1, stability * (growth + 1.0)))

    @staticmethod
    def next_forget_stability(
        difficulty: float,
        stability: float,
        retrievability: float,
        weights: tuple[float, ...] = DEFAULT_FSRS_WEIGHTS,
    ) -> float:
        """Calcula nova estabilidade S'_f após lapso (Again) em revisão."""
        raw = float(
            weights[11]
            * (difficulty ** (-weights[12]))
            * (((max(0.1, stability) + 1.0) ** weights[13]) - 1.0)
            * math.exp(weights[14] * (1.0 - retrievability))
        )
        return float(max(0.1, min(max(0.1, stability), raw)))

    @staticmethod
    def next_interval_days(stability: float, config: FSRSConfig) -> int:
        """Converte estabilidade S e retenção alvo r em intervalo inteiro em dias."""
        raw = float(
            (stability / FSRS_FACTOR) * ((config.desired_retention ** (1.0 / FSRS_DECAY)) - 1.0)
        )
        rounded = int(round(raw))
        return max(1, min(config.maximum_interval_days, rounded))

    @classmethod
    def _hard_step_minutes(cls, steps: tuple[int, ...], step_index: int) -> int:
        if step_index == 0 and len(steps) >= 2:
            return max(1, round((steps[0] + steps[1]) / 2))
        if len(steps) == 1:
            return max(1, round(steps[0] * 1.5))
        return steps[min(step_index, len(steps) - 1)]

    @classmethod
    def _review_state_intervals(
        cls, current: FSRSState, now: datetime, config: FSRSConfig
    ) -> dict[int, tuple[float, float, int]]:
        """Calcula (new_stability, new_difficulty, interval_days) para Hard/Good/Easy em REVIEW."""
        weights = config.weights
        now_utc = _ensure_utc(now)
        last_dt = _ensure_utc(current.last_reviewed_at) if current.last_reviewed_at else now_utc
        elapsed_days = max(0.0, (now_utc - last_dt).total_seconds() / 86400.0)
        base_s = max(0.1, current.stability)
        base_d = (
            current.difficulty if current.difficulty >= 1.0 else cls.init_difficulty(3, weights)
        )
        ret = cls.retrievability(elapsed_days, base_s)

        out: dict[int, tuple[float, float, int]] = {}
        for r in (RATING_HARD, RATING_GOOD, RATING_EASY):
            nd = cls.next_difficulty(base_d, r, weights)
            ns = cls.next_recall_stability(nd, base_s, ret, r, weights)
            ivl = cls.next_interval_days(ns, config)
            out[r] = (ns, nd, ivl)

        # Garante ordenação monotônica estilo Anki quando há tempo decorrido
        if elapsed_days >= 0.5:
            s_h, d_h, ivl_h = out[RATING_HARD]
            s_g, d_g, ivl_g = out[RATING_GOOD]
            s_e, d_e, ivl_e = out[RATING_EASY]
            ivl_g = max(ivl_g, ivl_h)
            ivl_e = min(config.maximum_interval_days, max(ivl_e, ivl_g + 1))
            out[RATING_GOOD] = (s_g, d_g, ivl_g)
            out[RATING_EASY] = (s_e, d_e, ivl_e)

        return out

    @classmethod
    def review(
        cls,
        current: FSRSState,
        rating: int,
        now: datetime,
        config: FSRSConfig | None = None,
    ) -> FSRSState:
        """Executa uma revisão FSRS completa retornando o próximo FSRSState."""
        cls.validate_rating(rating)
        cfg = config or FSRSConfig()
        weights = cfg.weights
        now_utc = _ensure_utc(now)

        if current.state == "NEW":
            init_s = cls.init_stability(rating, weights)
            init_d = cls.init_difficulty(rating, weights)
            reps = current.reps + 1

            if rating == RATING_EASY or not cfg.learning_steps:
                ivl = cls.next_interval_days(init_s, cfg)
                return FSRSState(
                    state="REVIEW",
                    stability=round(init_s, 4),
                    difficulty=round(init_d, 4),
                    due_at=now_utc + timedelta(days=ivl),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=current.lapses,
                    step_index=0,
                )

            if rating == RATING_AGAIN:
                delay = cfg.learning_steps[0]
                next_step = 0
            elif rating == RATING_HARD:
                delay = cls._hard_step_minutes(cfg.learning_steps, 0)
                next_step = 0
            else:  # GOOD
                if len(cfg.learning_steps) > 1:
                    delay = cfg.learning_steps[1]
                    next_step = 1
                else:
                    ivl = cls.next_interval_days(init_s, cfg)
                    return FSRSState(
                        state="REVIEW",
                        stability=round(init_s, 4),
                        difficulty=round(init_d, 4),
                        due_at=now_utc + timedelta(days=ivl),
                        last_reviewed_at=now_utc,
                        reps=reps,
                        lapses=current.lapses,
                        step_index=0,
                    )

            return FSRSState(
                state="LEARNING",
                stability=round(init_s, 4),
                difficulty=round(init_d, 4),
                due_at=now_utc + timedelta(minutes=delay),
                last_reviewed_at=now_utc,
                reps=reps,
                lapses=current.lapses,
                step_index=next_step,
            )

        if current.state == "LEARNING":
            reps = current.reps + 1
            base_s = (
                current.stability
                if current.stability > 0.0
                else cls.init_stability(rating, weights)
            )
            base_d = (
                current.difficulty
                if current.difficulty >= 1.0
                else cls.init_difficulty(rating, weights)
            )
            new_d = cls.next_difficulty(base_d, rating, weights)

            if rating == RATING_EASY or not cfg.learning_steps:
                grad_s = max(base_s, cls.init_stability(RATING_EASY, weights))
                ivl = cls.next_interval_days(grad_s, cfg)
                return FSRSState(
                    state="REVIEW",
                    stability=round(grad_s, 4),
                    difficulty=round(new_d, 4),
                    due_at=now_utc + timedelta(days=ivl),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=current.lapses,
                    step_index=0,
                )

            if rating == RATING_AGAIN:
                delay = cfg.learning_steps[0]
                return FSRSState(
                    state="LEARNING",
                    stability=round(min(base_s, cls.init_stability(RATING_AGAIN, weights)), 4),
                    difficulty=round(new_d, 4),
                    due_at=now_utc + timedelta(minutes=delay),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=current.lapses,
                    step_index=0,
                )

            if rating == RATING_HARD:
                delay = cls._hard_step_minutes(cfg.learning_steps, current.step_index)
                return FSRSState(
                    state="LEARNING",
                    stability=round(base_s, 4),
                    difficulty=round(new_d, 4),
                    due_at=now_utc + timedelta(minutes=delay),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=current.lapses,
                    step_index=current.step_index,
                )

            # GOOD
            next_step = current.step_index + 1
            if next_step < len(cfg.learning_steps):
                return FSRSState(
                    state="LEARNING",
                    stability=round(base_s, 4),
                    difficulty=round(new_d, 4),
                    due_at=now_utc + timedelta(minutes=cfg.learning_steps[next_step]),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=current.lapses,
                    step_index=next_step,
                )

            ivl = cls.next_interval_days(base_s, cfg)
            return FSRSState(
                state="REVIEW",
                stability=round(base_s, 4),
                difficulty=round(new_d, 4),
                due_at=now_utc + timedelta(days=ivl),
                last_reviewed_at=now_utc,
                reps=reps,
                lapses=current.lapses,
                step_index=0,
            )

        if current.state == "RELEARNING":
            reps = current.reps + 1
            base_s = max(0.1, current.stability)
            base_d = (
                current.difficulty
                if current.difficulty >= 1.0
                else cls.init_difficulty(rating, weights)
            )
            new_d = cls.next_difficulty(base_d, rating, weights)

            if rating == RATING_EASY or not cfg.relearning_steps:
                ivl = cls.next_interval_days(base_s, cfg)
                if rating == RATING_EASY:
                    ivl = min(cfg.maximum_interval_days, ivl + 1)
                return FSRSState(
                    state="REVIEW",
                    stability=round(base_s, 4),
                    difficulty=round(new_d, 4),
                    due_at=now_utc + timedelta(days=ivl),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=current.lapses,
                    step_index=0,
                )

            if rating == RATING_AGAIN:
                return FSRSState(
                    state="RELEARNING",
                    stability=round(base_s, 4),
                    difficulty=round(new_d, 4),
                    due_at=now_utc + timedelta(minutes=cfg.relearning_steps[0]),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=current.lapses,
                    step_index=0,
                )

            if rating == RATING_HARD:
                delay = cls._hard_step_minutes(cfg.relearning_steps, current.step_index)
                return FSRSState(
                    state="RELEARNING",
                    stability=round(base_s, 4),
                    difficulty=round(new_d, 4),
                    due_at=now_utc + timedelta(minutes=delay),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=current.lapses,
                    step_index=current.step_index,
                )

            # GOOD
            next_step = current.step_index + 1
            if next_step < len(cfg.relearning_steps):
                return FSRSState(
                    state="RELEARNING",
                    stability=round(base_s, 4),
                    difficulty=round(new_d, 4),
                    due_at=now_utc + timedelta(minutes=cfg.relearning_steps[next_step]),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=current.lapses,
                    step_index=next_step,
                )

            ivl = cls.next_interval_days(base_s, cfg)
            return FSRSState(
                state="REVIEW",
                stability=round(base_s, 4),
                difficulty=round(new_d, 4),
                due_at=now_utc + timedelta(days=ivl),
                last_reviewed_at=now_utc,
                reps=reps,
                lapses=current.lapses,
                step_index=0,
            )

        # REVIEW
        reps = current.reps + 1
        last_dt = _ensure_utc(current.last_reviewed_at) if current.last_reviewed_at else now_utc
        elapsed_days = max(0.0, (now_utc - last_dt).total_seconds() / 86400.0)
        base_s = max(0.1, current.stability)
        base_d = (
            current.difficulty if current.difficulty >= 1.0 else cls.init_difficulty(3, weights)
        )

        if rating == RATING_AGAIN:
            ret = cls.retrievability(elapsed_days, base_s)
            new_d = cls.next_difficulty(base_d, RATING_AGAIN, weights)
            new_s = cls.next_forget_stability(new_d, base_s, ret, weights)
            lapses = current.lapses + 1
            if cfg.relearning_steps:
                return FSRSState(
                    state="RELEARNING",
                    stability=round(new_s, 4),
                    difficulty=round(new_d, 4),
                    due_at=now_utc + timedelta(minutes=cfg.relearning_steps[0]),
                    last_reviewed_at=now_utc,
                    reps=reps,
                    lapses=lapses,
                    step_index=0,
                )
            ivl = cls.next_interval_days(new_s, cfg)
            return FSRSState(
                state="REVIEW",
                stability=round(new_s, 4),
                difficulty=round(new_d, 4),
                due_at=now_utc + timedelta(days=ivl),
                last_reviewed_at=now_utc,
                reps=reps,
                lapses=lapses,
                step_index=0,
            )

        intervals_map = cls._review_state_intervals(current, now_utc, cfg)
        new_s, new_d, ivl = intervals_map[rating]
        return FSRSState(
            state="REVIEW",
            stability=round(new_s, 4),
            difficulty=round(new_d, 4),
            due_at=now_utc + timedelta(days=ivl),
            last_reviewed_at=now_utc,
            reps=reps,
            lapses=current.lapses,
            step_index=0,
        )

    @staticmethod
    def format_interval(delta_seconds: float) -> str:
        """Formata um intervalo em rótulo compacto no estilo Anki ('1m', '10m', '4d', '1.2a')."""
        secs = max(0.0, delta_seconds)
        if secs < 60.0:
            return "<1m"
        if secs < 3600.0:
            return f"{max(1, round(secs / 60.0))}m"
        if secs < 86400.0:
            return f"{max(1, round(secs / 3600.0))}h"
        days = secs / 86400.0
        if days < 30.0:
            return f"{max(1, round(days))}d"
        if days < 365.0:
            months = round(days / 30.0, 1)
            return f"{int(months)}mês" if months == int(months) else f"{months}mês"
        years = round(days / 365.0, 1)
        return f"{int(years)}a" if years == int(years) else f"{years}a"

    @classmethod
    def preview_intervals(
        cls,
        current: FSRSState,
        now: datetime,
        config: FSRSConfig | None = None,
    ) -> dict[int, str]:
        """Retorna os rótulos de próximo intervalo para os 4 botões (1..4)."""
        now_utc = _ensure_utc(now)
        result: dict[int, str] = {}
        for rating in VALID_RATINGS:
            nxt = cls.review(current, rating, now_utc, config)
            delta_s = (_ensure_utc(nxt.due_at) - now_utc).total_seconds()
            result[rating] = cls.format_interval(delta_s)
        return result

    @staticmethod
    def derive_mastery_level(state: str, stability: float) -> int:
        """Deriva o nível RPG (0..6) a partir do estado e estabilidade FSRS em dias."""
        if state == "NEW" or stability <= 0.0:
            return 0
        if stability >= 180.0:
            return 6
        if stability >= 60.0:
            return 5
        if stability >= 21.0:
            return 4
        if stability >= 7.0:
            return 3
        if stability >= 3.0:
            return 2
        return 1
