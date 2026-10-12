"""Data contracts, schema definitions, and result structures for equity screening."""

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

import pandas as pd


class CombinationMode(StrEnum):
    """Boolean combination logic for multiple screening filter rules."""

    AND = "AND"
    OR = "OR"


@dataclass(frozen=True)
class FilterResult:
    """Evaluation result for an individual screening rule on a candidate."""

    rule_name: str
    passed: bool
    actual_value: float | None = None
    threshold_value: Any = None
    reason: str = ""


@dataclass
class CandidateData:
    """Input payload representing an instrument candidate for screening evaluation.

    Attributes:
        symbol: Canonical ticker symbol (e.g. 'RELIANCE', 'TCS').
        bars: Historical market data DataFrame (OHLCV, trade_date).
        price_basis: Price column to evaluate (default: 'adj_close' or 'close').
        sector: Optional sector classification.
        industry: Optional industry classification.
    """

    symbol: str
    bars: pd.DataFrame
    price_basis: str = "adj_close"
    sector: str | None = None
    industry: str | None = None

    def __post_init__(self) -> None:
        if not self.symbol or not self.symbol.strip():
            raise ValueError("Candidate symbol cannot be empty")
        self.symbol = self.symbol.strip().upper()
        if self.bars is None or self.bars.empty:
            raise ValueError(f"Candidate {self.symbol} has empty or None bars DataFrame")


@dataclass
class CandidateResult:
    """Comprehensive screening evaluation and ranking outcome for an instrument candidate."""

    symbol: str
    as_of_date: date
    included: bool
    exclusion_reasons: list[str] = field(default_factory=list)
    filter_results: dict[str, FilterResult] = field(default_factory=dict)
    indicator_values: dict[str, float] = field(default_factory=dict)
    raw_factor_scores: dict[str, float] = field(default_factory=dict)
    normalized_factor_scores: dict[str, float] = field(default_factory=dict)
    composite_score: float | None = None
    rank: int | None = None
    explanation: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass
class ScreeningReport:
    """Aggregated output from a stock screener execution run.

    Provides transparent auditability of both eligible and excluded candidates.
    """

    as_of_date: date
    combination_mode: CombinationMode
    total_evaluated: int
    included_count: int
    excluded_count: int
    candidates: list[CandidateResult]
    ranking_weights: dict[str, float] = field(default_factory=dict)
    disclaimer: str = (
        "DISCLAIMER: Quantitative screening outputs and factor rankings are historical "
        "analytical classifications for research purposes only. They do not constitute investment "
        "advice, recommendations, or guarantees of future performance."
    )

    @property
    def eligible_candidates(self) -> list[CandidateResult]:
        """Return only included candidates sorted by rank."""
        return sorted(
            [c for c in self.candidates if c.included and c.rank is not None],
            key=lambda c: c.rank if c.rank is not None else float("inf"),
        )

    @property
    def excluded_candidates(self) -> list[CandidateResult]:
        """Return excluded candidates."""
        return [c for c in self.candidates if not c.included]

    def to_dataframe(self, eligible_only: bool = True) -> pd.DataFrame:
        """Convert screening results to a structured Pandas DataFrame."""
        source = self.eligible_candidates if eligible_only else self.candidates
        rows = []
        for c in source:
            row = {
                "symbol": c.symbol,
                "as_of_date": c.as_of_date,
                "included": c.included,
                "rank": c.rank,
                "composite_score": c.composite_score,
                "explanation": c.explanation,
                "exclusion_reasons": "; ".join(c.exclusion_reasons) if c.exclusion_reasons else "",
            }
            # Add evaluated indicators
            for ind_name, ind_val in c.indicator_values.items():
                row[f"ind_{ind_name}"] = ind_val
            # Add factor scores
            for factor_name, score_val in c.normalized_factor_scores.items():
                row[f"factor_{factor_name}"] = score_val
            rows.append(row)
        return pd.DataFrame(rows)
