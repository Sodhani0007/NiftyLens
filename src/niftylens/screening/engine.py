"""Main equity screener execution engine orchestrating filters, ranking, and point-in-time auditing."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from niftylens.analytics.contracts import validate_analytics_input
from niftylens.analytics.momentum import calculate_rsi
from niftylens.analytics.returns import (
    calculate_annualized_volatility,
    calculate_rolling_period_returns,
)
from niftylens.analytics.trend import calculate_sma
from niftylens.screening.filters import BaseScreeningRule
from niftylens.screening.models import (
    CandidateData,
    CandidateResult,
    CombinationMode,
    FilterResult,
    ScreeningReport,
)
from niftylens.screening.ranking import CandidateRanker, RankingConfiguration
from niftylens.screening.universe import InstrumentUniverse


@dataclass
class ScreenerConfiguration:
    """Configures rules, combination logic, and ranking weights for a screening run."""

    rules: Sequence[BaseScreeningRule]
    combination_mode: CombinationMode = CombinationMode.AND
    ranking_config: RankingConfiguration | None = None
    default_price_basis: str = "adj_close"


class StockScreener:
    """Production-grade quantitative stock screening engine.

    Guarantees:
        - Strict point-in-time historical evaluation: Data after `as_of_date` is never seen.
        - Non-mutation: Candidate DataFrames are never modified.
        - Comprehensive auditability: Excluded candidates retain exact failure reasons.
        - Deterministic ranking and tie-breaking.
    """

    def __init__(self, config: ScreenerConfiguration) -> None:
        self.config = config
        self.ranker = CandidateRanker(config.ranking_config or RankingConfiguration())

    def screen_universe(
        self,
        universe: InstrumentUniverse | Sequence[CandidateData],
        as_of_date: date | str | None = None,
    ) -> ScreeningReport:
        """Alias for screen()."""
        return self.screen(universe=universe, as_of_date=as_of_date)

    def screen(
        self,
        universe: InstrumentUniverse | Sequence[CandidateData],
        as_of_date: date | str | None = None,
    ) -> ScreeningReport:
        """Execute screening and ranking over the instrument universe.

        Args:
            universe: Collection of candidate instruments with historical price series.
            as_of_date: Evaluation cutoff date. If None, uses latest date available per asset.

        Returns:
            ScreeningReport with ranked eligible candidates and auditable excluded candidates.
        """
        # Normalize input to list of CandidateData
        if isinstance(universe, InstrumentUniverse):
            candidates_list = universe.candidates
        else:
            candidates_list = list(universe)

        if not candidates_list:
            target_date = pd.to_datetime(as_of_date).date() if as_of_date else date.today()
            return ScreeningReport(
                as_of_date=target_date,
                combination_mode=self.config.combination_mode,
                total_evaluated=0,
                included_count=0,
                excluded_count=0,
                candidates=[],
                ranking_weights=self.ranker.config.weights,
            )

        # Parse evaluation cutoff date if provided
        eval_date: date | None = (
            pd.to_datetime(as_of_date).date() if as_of_date is not None else None
        )

        evaluated_results: list[CandidateResult] = []
        eligible_candidates: list[CandidateResult] = []

        for candidate in candidates_list:
            res = self._evaluate_candidate(candidate, eval_date)
            evaluated_results.append(res)
            if res.included:
                eligible_candidates.append(res)

        # Rank eligible candidates
        self.ranker.rank_candidates(eligible_candidates)

        # Derive final reporting as_of_date
        report_date = (
            eval_date
            if eval_date is not None
            else (
                max(c.as_of_date for c in evaluated_results) if evaluated_results else date.today()
            )
        )

        return ScreeningReport(
            as_of_date=report_date,
            combination_mode=self.config.combination_mode,
            total_evaluated=len(evaluated_results),
            included_count=len(eligible_candidates),
            excluded_count=len(evaluated_results) - len(eligible_candidates),
            candidates=evaluated_results,
            ranking_weights=self.ranker.config.weights,
        )

    def _evaluate_candidate(
        self,
        candidate: CandidateData,
        eval_date: date | None,
    ) -> CandidateResult:
        """Evaluate hard rules and compute factor scores for a single instrument."""
        price_col = candidate.price_basis or self.config.default_price_basis

        # 1. Filter historical bars strictly up to eval_date (Point-in-Time safety)
        bars_df = candidate.bars.copy()
        try:
            bars_df["trade_date"] = pd.to_datetime(bars_df["trade_date"]).dt.date
        except Exception as exc:
            return CandidateResult(
                symbol=candidate.symbol,
                as_of_date=eval_date or date.today(),
                included=False,
                exclusion_reasons=[f"Invalid trade_date format: {exc}"],
            )

        if eval_date is not None:
            bars_df = bars_df[bars_df["trade_date"] <= eval_date]

        if bars_df.empty:
            return CandidateResult(
                symbol=candidate.symbol,
                as_of_date=eval_date or date.today(),
                included=False,
                exclusion_reasons=[
                    f"No market data available on or before evaluation date ({eval_date})"
                ],
            )

        bars_df = bars_df.sort_values("trade_date").reset_index(drop=True)
        latest_date = bars_df["trade_date"].iloc[-1]

        # 2. Check price column presence
        if price_col not in bars_df.columns:
            return CandidateResult(
                symbol=candidate.symbol,
                as_of_date=latest_date,
                included=False,
                exclusion_reasons=[f"Price column '{price_col}' missing from bars"],
            )

        # 3. Evaluate each rule
        filter_results: dict[str, FilterResult] = {}
        exclusion_reasons: list[str] = []

        for rule in self.config.rules:
            f_res = rule.evaluate(bars_df, candidate.symbol, price_column=price_col)
            filter_results[rule.name] = f_res
            if not f_res.passed:
                exclusion_reasons.append(f"{rule.name}: {f_res.reason}")

        # 4. Determine inclusion status based on combination mode
        if not self.config.rules:
            included = True
        elif self.config.combination_mode == CombinationMode.AND:
            included = len(exclusion_reasons) == 0
        else:  # OR mode
            included = any(r.passed for r in filter_results.values())
            if not included:
                exclusion_reasons = ["No rules passed in OR combination mode"]

        # 5. Compute indicators & raw factor scores for ranking
        indicator_values: dict[str, float] = {}
        raw_factors: dict[str, float] = {}

        try:
            clean_df = validate_analytics_input(bars_df, price_column=price_col, min_observations=1)
            # Latest close
            latest_price = float(clean_df[price_col].iloc[-1])
            indicator_values["price"] = latest_price

            # Momentum factor: 20-day return (or total return if < 20 days)
            if len(clean_df) >= 21:
                ret_series = calculate_rolling_period_returns(
                    clean_df, window=20, price_column=price_col
                )
                mom = float(ret_series.iloc[-1])
            elif len(clean_df) >= 2:
                p0 = float(clean_df[price_col].iloc[0])
                mom = (latest_price - p0) / p0
            else:
                mom = 0.0
            raw_factors["momentum"] = mom if not np.isnan(mom) else 0.0
            indicator_values["momentum_20d"] = raw_factors["momentum"]

            # Trend strength factor: (Price - SMA50) / SMA50
            if len(clean_df) >= 50:
                sma50 = calculate_sma(clean_df, window=50, price_column=price_col)
                sma50_val = float(sma50.iloc[-1])
                trend_val = (latest_price - sma50_val) / sma50_val if sma50_val > 0 else 0.0
                indicator_values["sma_50"] = sma50_val
            else:
                trend_val = 0.0
            raw_factors["trend_strength"] = trend_val if not np.isnan(trend_val) else 0.0
            indicator_values["trend_strength"] = raw_factors["trend_strength"]

            # Volatility penalty factor: Annualized volatility
            if len(clean_df) >= 5:
                vol = calculate_annualized_volatility(clean_df, price_column=price_col)
                raw_factors["volatility_penalty"] = vol if not np.isnan(vol) else 0.20
            else:
                raw_factors["volatility_penalty"] = 0.20
            indicator_values["annualized_volatility"] = raw_factors["volatility_penalty"]

            # Liquidity factor: Logarithm of 20-day average turnover
            if "volume" in clean_df.columns and len(clean_df) >= 5:
                turnover = (clean_df[price_col] * clean_df["volume"]).tail(20)
                mean_to = float(turnover.mean())
                raw_factors["liquidity"] = float(np.log(max(mean_to, 1.0)))
                indicator_values["avg_turnover_20d"] = mean_to
            else:
                raw_factors["liquidity"] = 0.0

            # RSI(14)
            if len(clean_df) >= 15:
                rsi = calculate_rsi(clean_df, period=14, price_column=price_col)
                indicator_values["rsi_14"] = float(rsi.iloc[-1])

        except Exception:
            # Fallback for factor computation errors
            raw_factors = {
                "momentum": 0.0,
                "trend_strength": 0.0,
                "volatility_penalty": 0.20,
                "liquidity": 0.0,
            }

        return CandidateResult(
            symbol=candidate.symbol,
            as_of_date=latest_date,
            included=included,
            exclusion_reasons=exclusion_reasons if not included else [],
            filter_results=filter_results,
            indicator_values=indicator_values,
            raw_factor_scores=raw_factors,
            explanation="" if not included else "Passed hard screening rules; awaiting ranking.",
        )
