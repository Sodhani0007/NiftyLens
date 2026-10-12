"""Unit tests for scoring, normalization, and explainable ranking engine."""

import math
from datetime import date

import pytest

from niftylens.screening.models import CandidateResult
from niftylens.screening.ranking import (
    CandidateRanker,
    RankingConfiguration,
    normalize_factor_series,
)


def test_normalize_factor_series_standard():
    # 3 candidates: values [10.0, 20.0, 30.0]
    raw = [10.0, 20.0, 30.0]
    norm = normalize_factor_series(raw)
    assert math.isclose(norm[0], 0.0, abs_tol=1e-6)
    assert math.isclose(norm[1], 0.5, abs_tol=1e-6)
    assert math.isclose(norm[2], 1.0, abs_tol=1e-6)

    # Inverted (e.g. volatility penalty where lower is better)
    norm_inv = normalize_factor_series(raw, invert=True)
    assert math.isclose(norm_inv[0], 1.0, abs_tol=1e-6)
    assert math.isclose(norm_inv[1], 0.5, abs_tol=1e-6)
    assert math.isclose(norm_inv[2], 0.0, abs_tol=1e-6)


def test_normalize_factor_series_zero_variance():
    # All values identical -> fallback to 0.5
    raw = [100.0, 100.0, 100.0]
    norm = normalize_factor_series(raw)
    assert norm == [0.5, 0.5, 0.5]


def test_normalize_factor_series_single_item_and_empty():
    assert normalize_factor_series([]) == []
    assert normalize_factor_series([42.0]) == [1.0]
    assert normalize_factor_series([None]) == [0.0]


def test_ranking_configuration_weight_normalization():
    config = RankingConfiguration(
        weights={
            "momentum": 2.0,
            "trend_strength": 2.0,
        }
    )
    # Total sum is 4.0, normalized weights should be 0.5 each
    assert math.isclose(config.weights["momentum"], 0.5, abs_tol=1e-6)
    assert math.isclose(config.weights["trend_strength"], 0.5, abs_tol=1e-6)

    with pytest.raises(ValueError, match="cannot be empty"):
        RankingConfiguration(weights={})

    with pytest.raises(ValueError, match="must be non-negative"):
        RankingConfiguration(weights={"momentum": -0.1})

    with pytest.raises(ValueError, match="must be strictly positive"):
        RankingConfiguration(weights={"momentum": 0.0})


def test_candidate_ranker_deterministic_tie_breaking():
    # Construct 3 eligible candidates
    # C1 and C2 have identical composite score, but C1 has higher raw momentum
    # C2 and C3 have identical composite score and momentum, but sorted alphabetically by symbol
    today = date(2024, 1, 31)

    c1 = CandidateResult(
        symbol="TCS",
        as_of_date=today,
        included=True,
        raw_factor_scores={
            "momentum": 0.25,
            "trend_strength": 0.10,
            "volatility_penalty": 0.15,
            "liquidity": 15.0,
        },
    )
    c2 = CandidateResult(
        symbol="INFY",
        as_of_date=today,
        included=True,
        raw_factor_scores={
            "momentum": 0.20,
            "trend_strength": 0.10,
            "volatility_penalty": 0.15,
            "liquidity": 15.0,
        },
    )
    c3 = CandidateResult(
        symbol="WIPRO",
        as_of_date=today,
        included=True,
        raw_factor_scores={
            "momentum": 0.20,
            "trend_strength": 0.10,
            "volatility_penalty": 0.15,
            "liquidity": 15.0,
        },
    )

    ranker = CandidateRanker()
    ranked = ranker.rank_candidates([c1, c2, c3])

    assert len(ranked) == 3
    # c1 has highest momentum -> Rank 1
    assert ranked[0].symbol == "TCS"
    assert ranked[0].rank == 1
    # INFY and WIPRO: identical scores and momentum, INFY is alphabetically before WIPRO
    assert ranked[1].symbol == "INFY"
    assert ranked[1].rank == 2
    assert ranked[2].symbol == "WIPRO"
    assert ranked[2].rank == 3

    # Verify explanations are generated
    assert "Rank #1" in ranked[0].explanation
    assert "Breakdown:" in ranked[0].explanation
