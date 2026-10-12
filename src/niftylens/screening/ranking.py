"""Configurable and explainable multi-factor scoring and ranking engine."""

from dataclasses import dataclass, field

import numpy as np

from niftylens.screening.models import CandidateResult


@dataclass
class RankingConfiguration:
    """Configuration for multi-factor candidate scoring and ranking.

    Supported Factors:
        - 'momentum': 20-day historical return. Higher is better.
        - 'trend_strength': (Price - SMA50) / SMA50. Higher is better.
        - 'volatility_penalty': Historical annualized volatility. Inverted: Lower volatility gets higher score.
        - 'liquidity': Logarithm of 20-day average daily turnover. Higher is better.

    Weights must be non-negative and are automatically normalized to sum to 1.0.
    """

    weights: dict[str, float] = field(
        default_factory=lambda: {
            "momentum": 0.35,
            "trend_strength": 0.30,
            "volatility_penalty": 0.20,
            "liquidity": 0.15,
        }
    )

    def __post_init__(self) -> None:
        if not self.weights:
            raise ValueError("Ranking weights dictionary cannot be empty")

        for factor, weight in self.weights.items():
            if weight < 0:
                raise ValueError(f"Factor weight for '{factor}' must be non-negative. Got {weight}")

        total_weight = sum(self.weights.values())
        if total_weight <= 0:
            raise ValueError("Sum of ranking weights must be strictly positive (> 0)")

        # Normalize weights so they sum strictly to 1.0
        self.weights = {k: v / total_weight for k, v in self.weights.items()}


def normalize_factor_series(
    values: list[float | None],
    invert: bool = False,
) -> list[float]:
    """Normalize a list of raw factor values across the cross-sectional universe into [0.0, 1.0].

    Zero-Variance & Edge Cases:
        - If all valid values are identical (variance == 0), assigns 0.5 to all candidates.
        - If values is empty or single-item, assigns 1.0.
        - Missing or NaN values receive a fallback score of 0.0.

    Args:
        values: Raw factor values per candidate.
        invert: If True, inverts the normalized score (1.0 - z) so smaller raw values get higher scores.

    Returns:
        List of normalized scores in range [0.0, 1.0].
    """
    if not values:
        return []

    valid_vals = [v for v in values if v is not None and not np.isnan(v)]
    if not valid_vals:
        return [0.0] * len(values)

    if len(valid_vals) == 1:
        return [1.0 if v is not None and not np.isnan(v) else 0.0 for v in values]

    min_v = min(valid_vals)
    max_v = max(valid_vals)

    # Zero-variance check
    if abs(max_v - min_v) < 1e-12:
        return [0.5 if v is not None and not np.isnan(v) else 0.0 for v in values]

    normed = []
    for v in values:
        if v is None or np.isnan(v):
            normed.append(0.0)
        else:
            z = (v - min_v) / (max_v - min_v)
            if invert:
                z = 1.0 - z
            normed.append(float(np.clip(z, 0.0, 1.0)))

    return normed


class CandidateRanker:
    """Scores and ranks eligible candidates using normalized factor contributions."""

    def __init__(self, config: RankingConfiguration | None = None) -> None:
        self.config = config or RankingConfiguration()

    def rank_candidates(
        self,
        eligible_candidates: list[CandidateResult],
    ) -> list[CandidateResult]:
        """Compute composite scores and assign deterministic ranks to candidates.

        Deterministic Tie-Breaking Rule:
            Candidates are ordered descending by:
            1. Composite score (rounded to 6 decimals).
            2. Raw momentum score (rounded to 6 decimals).
            3. Symbol string alphabetically ascending (e.g. 'INFY' before 'TCS').

        Args:
            eligible_candidates: List of CandidateResult items that passed hard filters.

        Returns:
            The candidates list with 'composite_score', 'rank', and 'explanation' populated.
        """
        if not eligible_candidates:
            return []

        weights = self.config.weights

        # 1. Collect raw factor vectors
        raw_factor_table: dict[str, list[float | None]] = {factor: [] for factor in weights}

        for candidate in eligible_candidates:
            for factor in weights:
                val = candidate.raw_factor_scores.get(factor)
                raw_factor_table[factor].append(val)

        # 2. Normalize each factor cross-sectionally
        norm_factor_table: dict[str, list[float]] = {}
        for factor in weights:
            invert = factor == "volatility_penalty"
            norm_factor_table[factor] = normalize_factor_series(
                raw_factor_table[factor], invert=invert
            )

        # 3. Compute composite scores and factor breakdowns
        scored_candidates = []
        for i, candidate in enumerate(eligible_candidates):
            comp_score = 0.0
            explanation_parts = []

            for factor, weight in weights.items():
                norm_val = norm_factor_table[factor][i]
                candidate.normalized_factor_scores[factor] = round(norm_val, 4)
                contribution = weight * norm_val
                comp_score += contribution
                explanation_parts.append(
                    f"{factor}: (norm={norm_val:.2f} * wt={weight:.2f}) -> {contribution:.4f}"
                )

            candidate.composite_score = round(comp_score, 6)
            raw_momentum = candidate.raw_factor_scores.get("momentum", 0.0)

            scored_candidates.append(
                (
                    candidate.composite_score,
                    raw_momentum,
                    candidate.symbol,
                    candidate,
                    "; ".join(explanation_parts),
                )
            )

        # 4. Sort with deterministic tie-breaking
        scored_candidates.sort(key=lambda x: (-x[0], -x[1], x[2]))

        # 5. Assign 1-indexed ranks and format explanations
        ranked_results = []
        for rank_idx, (score, _, symbol, candidate, factor_breakdown) in enumerate(
            scored_candidates, start=1
        ):
            candidate.rank = rank_idx
            candidate.explanation = (
                f"Rank #{rank_idx} ({symbol}) with score {score:.4f}. "
                f"Breakdown: [{factor_breakdown}]."
            )
            ranked_results.append(candidate)

        return ranked_results
