"""Testes unitários completos do motor FSRS-4.5 em Python puro (100% de cobertura)."""

from datetime import UTC, datetime, timedelta

import pytest

from src.domain.exceptions import DomainValidationError
from src.domain.fsrs import (
    DEFAULT_FSRS_WEIGHTS,
    RATING_AGAIN,
    RATING_EASY,
    RATING_GOOD,
    RATING_HARD,
    FSRSConfig,
    FSRSSchedulerService,
    FSRSState,
    parse_steps,
)


def test_parse_steps_valid_and_invalid() -> None:
    """Valida parsing de strings de passos de aprendizagem e erros de entrada."""
    assert parse_steps("1, 10") == (1, 10)
    assert parse_steps("5") == (5,)
    assert parse_steps(" , ") == ()
    with pytest.raises(DomainValidationError, match="1440"):
        parse_steps("1, 0")
    with pytest.raises(DomainValidationError, match="inválido"):
        parse_steps("abc")


def test_fsrs_config_validation_and_from_strings() -> None:
    """Valida criação e invariantes de FSRSConfig."""
    cfg = FSRSConfig.from_strings(0.90, "1,10", "10", 36500)
    assert cfg.learning_steps == (1, 10)
    assert cfg.relearning_steps == (10,)

    with pytest.raises(DomainValidationError, match="retenção"):
        FSRSConfig(desired_retention=0.50)
    with pytest.raises(DomainValidationError, match="intervalo máximo"):
        FSRSConfig(maximum_interval_days=0)
    with pytest.raises(DomainValidationError, match="17 pesos"):
        FSRSConfig(weights=(1.0, 2.0))


def test_fsrs_state_validation() -> None:
    """Valida invariantes de FSRSState."""
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    with pytest.raises(DomainValidationError, match="Estado FSRS"):
        FSRSState(state="INVALID", stability=0.0, difficulty=0.0, due_at=now)
    with pytest.raises(DomainValidationError, match="Estabilidade"):
        FSRSState(state="NEW", stability=-1.0, difficulty=0.0, due_at=now)
    with pytest.raises(DomainValidationError, match="Dificuldade"):
        FSRSState(state="NEW", stability=0.0, difficulty=11.0, due_at=now)
    with pytest.raises(DomainValidationError, match="Contadores"):
        FSRSState(state="NEW", stability=0.0, difficulty=0.0, due_at=now, reps=-1)


def test_rating_and_difficulty_label_validation() -> None:
    """Valida botões 1..4 e rótulos textuais para FSRS."""
    assert FSRSSchedulerService.validate_rating(RATING_GOOD) == 3
    with pytest.raises(DomainValidationError):
        FSRSSchedulerService.validate_rating(5)

    assert FSRSSchedulerService.parse_difficulty_label("AGAIN") == RATING_AGAIN
    assert FSRSSchedulerService.parse_difficulty_label("hard") == RATING_HARD
    assert FSRSSchedulerService.parse_difficulty_label("good") == RATING_GOOD
    assert FSRSSchedulerService.parse_difficulty_label("easy") == RATING_EASY
    with pytest.raises(DomainValidationError):
        FSRSSchedulerService.parse_difficulty_label("unknown")


def test_fsrs_formulas_and_interval_bounds() -> None:
    """Verifica fórmulas FSRS-4.5, clamps e limites de intervalo."""
    s1 = FSRSSchedulerService.init_stability(RATING_AGAIN)
    s4 = FSRSSchedulerService.init_stability(RATING_EASY)
    assert s4 > s1 > 0.0
    d1 = FSRSSchedulerService.init_difficulty(RATING_AGAIN)
    d4 = FSRSSchedulerService.init_difficulty(RATING_EASY)
    assert 1.0 <= d4 < d1 <= 10.0

    # Naive datetime normalizada para UTC e elapsed_days <= 0 / stability <= 0
    assert FSRSSchedulerService.retrievability(0.0, 10.0) == 1.0
    assert FSRSSchedulerService.retrievability(5.0, 0.0) == 0.0
    assert 0.0 < FSRSSchedulerService.retrievability(10.0, 10.0) < 1.0

    s_rec = FSRSSchedulerService.next_recall_stability(5.0, 10.0, 0.9, RATING_HARD)
    s_rec_easy = FSRSSchedulerService.next_recall_stability(5.0, 10.0, 0.9, RATING_EASY)
    assert s_rec_easy > s_rec > 10.0

    s_forget = FSRSSchedulerService.next_forget_stability(6.0, 20.0, 0.85, DEFAULT_FSRS_WEIGHTS)
    assert 0.1 <= s_forget <= 20.0

    assert FSRSSchedulerService.next_interval_days(0.1, FSRSConfig()) == 1
    assert (
        FSRSSchedulerService.next_interval_days(999999.0, FSRSConfig(maximum_interval_days=30))
        == 30
    )


def test_review_new_learning_review_and_relearning_transitions() -> None:
    """Testa todas as transições de estado FSRS-4.5 (NEW, LEARNING, REVIEW, RELEARNING)."""
    now = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    naive_now = datetime(2026, 11, 29, 10, 0)
    cfg = FSRSConfig(learning_steps=(1, 10), relearning_steps=(10,))

    new_card = FSRSState(state="NEW", stability=0.0, difficulty=0.0, due_at=naive_now)

    # NEW -> AGAIN vai para passo 0 (1m) em LEARNING
    st_again = FSRSSchedulerService.review(new_card, RATING_AGAIN, now, cfg)
    assert st_again.state == "LEARNING"
    assert st_again.step_index == 0
    assert st_again.due_at == now + timedelta(minutes=1)

    # NEW -> HARD (com >=2 passos: média (1+10)/2 = 6m)
    st_hard = FSRSSchedulerService.review(new_card, RATING_HARD, now, cfg)
    assert st_hard.state == "LEARNING"
    assert st_hard.due_at == now + timedelta(minutes=6)

    # NEW -> HARD com apenas 1 passo (1.5x do passo único)
    cfg_single = FSRSConfig(learning_steps=(10,), relearning_steps=(10,))
    st_hard_single = FSRSSchedulerService.review(new_card, RATING_HARD, now, cfg_single)
    assert st_hard_single.due_at == now + timedelta(minutes=15)

    # NEW -> GOOD com multi-step vai para passo 1 (10m)
    st_good = FSRSSchedulerService.review(new_card, RATING_GOOD, now, cfg)
    assert st_good.state == "LEARNING"
    assert st_good.step_index == 1

    # NEW -> GOOD com 1 passo gradua direto para REVIEW
    st_good_grad = FSRSSchedulerService.review(new_card, RATING_GOOD, now, cfg_single)
    assert st_good_grad.state == "REVIEW"

    # NEW -> EASY gradua direto para REVIEW
    st_easy = FSRSSchedulerService.review(new_card, RATING_EASY, now, cfg)
    assert st_easy.state == "REVIEW"
    assert st_easy.due_at > now

    # LEARNING -> AGAIN reseta passo, HARD repete passo atual, GOOD avança/gradua, EASY gradua
    lrn = FSRSState(
        state="LEARNING",
        stability=2.0,
        difficulty=5.0,
        due_at=now,
        last_reviewed_at=now - timedelta(minutes=1),
        reps=1,
        step_index=0,
    )
    assert FSRSSchedulerService.review(lrn, RATING_AGAIN, now, cfg).step_index == 0
    assert FSRSSchedulerService.review(lrn, RATING_HARD, now, cfg).state == "LEARNING"
    lrn_step0_good = FSRSSchedulerService.review(lrn, RATING_GOOD, now, cfg)
    assert lrn_step0_good.step_index == 1
    assert (
        FSRSSchedulerService.review(
            lrn_step0_good, RATING_GOOD, now + timedelta(minutes=10), cfg
        ).state
        == "REVIEW"
    )
    assert FSRSSchedulerService.review(lrn, RATING_EASY, now, cfg).state == "REVIEW"

    # REVIEW -> AGAIN vai para RELEARNING e incrementa lapses
    rev = FSRSState(
        state="REVIEW",
        stability=15.0,
        difficulty=5.0,
        due_at=now,
        last_reviewed_at=now - timedelta(days=15),
        reps=4,
        lapses=0,
    )
    rev_again = FSRSSchedulerService.review(rev, RATING_AGAIN, now, cfg)
    assert rev_again.state == "RELEARNING"
    assert rev_again.lapses == 1

    # REVIEW -> HARD / GOOD / EASY mantém ordering estrito de intervalos
    rev_hard = FSRSSchedulerService.review(rev, RATING_HARD, now, cfg)
    rev_good = FSRSSchedulerService.review(rev, RATING_GOOD, now, cfg)
    rev_easy = FSRSSchedulerService.review(rev, RATING_EASY, now, cfg)
    assert rev_hard.state == rev_good.state == rev_easy.state == "REVIEW"
    assert rev_hard.due_at <= rev_good.due_at <= rev_easy.due_at

    # REVIEW garantindo branch where last_reviewed_at is None
    rev_no_last = FSRSState(state="REVIEW", stability=5.0, difficulty=5.0, due_at=now, reps=1)
    assert FSRSSchedulerService.review(rev_no_last, RATING_GOOD, now, cfg).state == "REVIEW"

    # RELEARNING -> AGAIN, HARD (clamped step_index fora do range), GOOD (multi-step + gradua), EASY
    rel = FSRSState(
        state="RELEARNING",
        stability=3.0,
        difficulty=6.0,
        due_at=now,
        last_reviewed_at=now - timedelta(minutes=10),
        reps=5,
        lapses=1,
        step_index=5,
    )
    assert FSRSSchedulerService.review(rel, RATING_AGAIN, now, cfg).state == "RELEARNING"
    assert FSRSSchedulerService.review(rel, RATING_HARD, now, cfg).state == "RELEARNING"
    assert FSRSSchedulerService.review(rel, RATING_GOOD, now, cfg).state == "REVIEW"
    assert FSRSSchedulerService.review(rel, RATING_EASY, now, cfg).state == "REVIEW"

    # RELEARNING com 2 passos (step 0 -> step 1 com GOOD)
    cfg_multi_rel = FSRSConfig(learning_steps=(1, 10), relearning_steps=(5, 15))
    rel_step0 = FSRSState(
        state="RELEARNING", stability=3.0, difficulty=6.0, due_at=now, step_index=0
    )
    assert FSRSSchedulerService.review(rel_step0, RATING_GOOD, now, cfg_multi_rel).step_index == 1

    # REVIEW -> AGAIN sem relearning_steps permanece em REVIEW agendado
    cfg_no_rel = FSRSConfig(learning_steps=(1,), relearning_steps=())
    assert FSRSSchedulerService.review(rev, RATING_AGAIN, now, cfg_no_rel).state == "REVIEW"


def test_preview_format_interval_and_derive_mastery_level() -> None:
    """Valida preview de 4 botões, formatação humana e mapeamento RPG nível 0..6."""
    now = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    new_state = FSRSState(state="NEW", stability=0.0, difficulty=0.0, due_at=now)
    previews = FSRSSchedulerService.preview_intervals(new_state, now)
    assert set(previews.keys()) == {1, 2, 3, 4}

    assert FSRSSchedulerService.format_interval(10) == "<1m"
    assert FSRSSchedulerService.format_interval(600) == "10m"
    assert FSRSSchedulerService.format_interval(7200) == "2h"
    assert FSRSSchedulerService.format_interval(5 * 86400) == "5d"
    assert FSRSSchedulerService.format_interval(45 * 86400) == "1.5mês"
    assert FSRSSchedulerService.format_interval(400 * 86400) == "1.1a"

    assert FSRSSchedulerService.derive_mastery_level("NEW", 100.0) == 0
    assert FSRSSchedulerService.derive_mastery_level("LEARNING", 0.0) == 0
    assert FSRSSchedulerService.derive_mastery_level("LEARNING", 1.5) == 1
    assert FSRSSchedulerService.derive_mastery_level("REVIEW", 0.5) == 1
    assert FSRSSchedulerService.derive_mastery_level("REVIEW", 4.0) == 2
    assert FSRSSchedulerService.derive_mastery_level("REVIEW", 10.0) == 3
    assert FSRSSchedulerService.derive_mastery_level("REVIEW", 21.0) == 4
    assert FSRSSchedulerService.derive_mastery_level("REVIEW", 70.0) == 5
    assert FSRSSchedulerService.derive_mastery_level("REVIEW", 200.0) == 6
