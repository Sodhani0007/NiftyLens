"""Historical market data integrity auditing, data trust gating, and authoritative reconciliation."""

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

import pandas as pd

from niftylens.etl.corporate_actions import CorporateActionAdjuster, CorporateActionEvent


class DataTrustStatus(StrEnum):
    """Data trust and independent verification classification levels."""

    VALIDATED = (
        "VALIDATED"  # Reconciled against independent authoritative reference within tolerance
    )
    DISCREPANCY = (
        "DISCREPANCY"  # Comparison against independent reference failed or exceeded tolerance
    )
    UNRESOLVED = (
        "UNRESOLVED"  # Evidence or reference availability does not conclusively resolve discrepancy
    )
    NOT_CHECKED = "NOT_CHECKED"  # Internal invariant checks only; no independent reference comparison performed


@dataclass
class DiscrepancyRecord:
    """Detailed record of a detected data anomaly or reconciliation discrepancy."""

    symbol: str
    trade_date: date
    field: str
    observed_value: Any
    reference_value: Any
    field_type: str = "PRICE"  # "PRICE", "VOLUME", "CALENDAR", "SCHEMA"
    difference: float | None = None
    pct_difference: float | None = None
    severity: str = "WARNING"
    description: str = ""


@dataclass
class ExchangeReferenceArtifact:
    """Metadata and container for an independently sourced exchange reference dataset."""

    symbol: str
    exchange: str = "NSE"
    source_name: str = "OFFICIAL_NSE_BHAVCOPY"
    source_url: str | None = None
    retrieval_timestamp: str | None = None
    file_path: str | None = None
    sha256_hash: str | None = None
    adjustment_basis: str = "UNADJUSTED_FLOOR"  # "UNADJUSTED_FLOOR", "RETROACTIVELY_SPLIT_ADJUSTED"
    is_authenticated: bool = True
    verification_status: str = "VERIFIED"  # "VERIFIED", "UNVERIFIED"
    provenance_notes: str = ""
    data: pd.DataFrame = field(default_factory=pd.DataFrame)


@dataclass
class ReconciliationReport:
    """Auditable reconciliation report comparing dataset observations against reference records."""

    symbol: str
    sample_start: date
    sample_end: date
    total_bars_evaluated: int
    tolerance_pct: float
    passed: bool
    trust_status: DataTrustStatus = DataTrustStatus.NOT_CHECKED
    observed_source: str = "UNKNOWN"
    reference_source: str = "UNKNOWN"
    is_reference_authenticated: bool = True
    reference_artifact_hash: str | None = None
    price_checks_count: int = 0
    price_matches_count: int = 0
    price_mismatches_count: int = 0
    volume_checks_count: int = 0
    volume_matches_count: int = 0
    volume_mismatches_count: int = 0
    missing_in_observed_count: int = 0
    extra_in_observed_count: int = 0
    discrepancies: list[DiscrepancyRecord] = field(default_factory=list)
    reconciliation_notes: list[str] = field(default_factory=list)

    @property
    def discrepancy_count(self) -> int:
        return len(self.discrepancies)

    def to_dataframe(self) -> pd.DataFrame:
        """Convert discrepancies into an audit DataFrame."""
        if not self.discrepancies:
            return pd.DataFrame(
                columns=[
                    "symbol",
                    "trade_date",
                    "field",
                    "field_type",
                    "observed_value",
                    "reference_value",
                    "difference",
                    "pct_difference",
                    "severity",
                    "description",
                ]
            )
        return pd.DataFrame([d.__dict__ for d in self.discrepancies])

    def summary_dict(self) -> dict[str, Any]:
        """Return machine-readable structured audit summary."""
        return {
            "symbol": self.symbol,
            "sample_start": str(self.sample_start),
            "sample_end": str(self.sample_end),
            "total_bars_evaluated": self.total_bars_evaluated,
            "trust_status": self.trust_status.value
            if hasattr(self.trust_status, "value")
            else str(self.trust_status),
            "passed": self.passed,
            "tolerance_pct": self.tolerance_pct,
            "observed_source": self.observed_source,
            "reference_source": self.reference_source,
            "is_reference_authenticated": self.is_reference_authenticated,
            "reference_artifact_hash": self.reference_artifact_hash,
            "price_checks": {
                "total": self.price_checks_count,
                "matches": self.price_matches_count,
                "mismatches": self.price_mismatches_count,
            },
            "volume_checks": {
                "total": self.volume_checks_count,
                "matches": self.volume_matches_count,
                "mismatches": self.volume_mismatches_count,
            },
            "calendar": {
                "missing_in_observed": self.missing_in_observed_count,
                "extra_in_observed": self.extra_in_observed_count,
            },
            "discrepancy_count": self.discrepancy_count,
        }


class HistoricalDataReconciler:
    """Verifies historical observations against bar invariants and authoritative reference datasets."""

    def __init__(
        self,
        tolerance_pct: float = 0.5,
        volume_tolerance_pct: float | None = 2.0,
        check_volume: bool = True,
    ) -> None:
        """Initialize reconciler with explicit price and volume percentage tolerances."""
        self.tolerance_pct = tolerance_pct
        self.price_tolerance_pct = tolerance_pct
        self.volume_tolerance_pct = volume_tolerance_pct
        self.check_volume = check_volume

    def check_bar_integrity(self, df: pd.DataFrame, symbol: str) -> list[DiscrepancyRecord]:
        """Perform bar-level mathematical and calendar invariant validation."""
        anomalies: list[DiscrepancyRecord] = []
        if df.empty:
            return anomalies

        sorted_df = df.sort_values("trade_date").reset_index(drop=True)

        for _, row in sorted_df.iterrows():
            t_date = row["trade_date"]
            if isinstance(t_date, str):
                t_date = pd.to_datetime(t_date).date()

            o, h, l_val, c = row["open"], row["high"], row["low"], row["close"]
            v = row.get("volume", 0)

            # 1. Price positivity
            if any(p <= 0 for p in [o, h, l_val, c]):
                anomalies.append(
                    DiscrepancyRecord(
                        symbol=symbol,
                        trade_date=t_date,
                        field="price_positivity",
                        field_type="PRICE",
                        observed_value={"open": o, "high": h, "low": l_val, "close": c},
                        reference_value="> 0.0",
                        severity="ERROR",
                        description="Non-positive price observed in bar",
                    )
                )

            # 2. High bounding condition
            max_body = max(o, c)
            if h < max_body:
                anomalies.append(
                    DiscrepancyRecord(
                        symbol=symbol,
                        trade_date=t_date,
                        field="high_bound",
                        field_type="PRICE",
                        observed_value=h,
                        reference_value=max_body,
                        difference=max_body - h,
                        severity="ERROR",
                        description=f"High ({h}) is less than max(open, close) ({max_body})",
                    )
                )

            # 3. Low bounding condition
            min_body = min(o, c)
            if l_val > min_body:
                anomalies.append(
                    DiscrepancyRecord(
                        symbol=symbol,
                        trade_date=t_date,
                        field="low_bound",
                        field_type="PRICE",
                        observed_value=l_val,
                        reference_value=min_body,
                        difference=l_val - min_body,
                        severity="ERROR",
                        description=f"Low ({l_val}) is greater than min(open, close) ({min_body})",
                    )
                )

            # 4. Volume positivity
            if v < 0:
                anomalies.append(
                    DiscrepancyRecord(
                        symbol=symbol,
                        trade_date=t_date,
                        field="volume",
                        field_type="VOLUME",
                        observed_value=v,
                        reference_value=">= 0",
                        severity="ERROR",
                        description=f"Negative volume ({v}) observed",
                    )
                )

        return anomalies

    def reconcile_against_reference(
        self,
        observed_df: pd.DataFrame,
        reference_df: pd.DataFrame | ExchangeReferenceArtifact,
        symbol: str,
        observed_source: str = "OBSERVED_FEED",
        reference_source: str = "REFERENCE_FEED",
        is_reference_authenticated: bool | None = None,
        reference_hash: str | None = None,
    ) -> ReconciliationReport:
        """Compare downloaded provider observations against an authoritative reference dataset.

        Enforces:
            - Like-for-like field comparison (Open vs Open, High vs High, Low vs Low, Close vs Close).
            - Separate tracking of price and volume discrepancies.
            - Explicit recording of missing sessions vs value mismatches.
            - Verification of reference provenance and cryptographic authentication status.
            - Trust status assignment (VALIDATED vs DISCREPANCY vs UNRESOLVED vs NOT_CHECKED).
        """
        discrepancies: list[DiscrepancyRecord] = []
        notes: list[str] = []

        is_auth = True
        ref_hash = reference_hash
        if isinstance(reference_df, ExchangeReferenceArtifact):
            ref_data = reference_df.data
            reference_source = reference_df.source_name
            is_auth = reference_df.is_authenticated
            ref_hash = reference_df.sha256_hash
            if reference_df.adjustment_basis != "UNADJUSTED_FLOOR":
                notes.append(f"Reference adjustment basis: {reference_df.adjustment_basis}")
        else:
            ref_data = reference_df
            if is_reference_authenticated is not None:
                is_auth = is_reference_authenticated

        if observed_df.empty or ref_data.empty:
            return ReconciliationReport(
                symbol=symbol,
                sample_start=date.today(),
                sample_end=date.today(),
                total_bars_evaluated=0,
                tolerance_pct=self.price_tolerance_pct,
                passed=False,
                trust_status=DataTrustStatus.UNRESOLVED,
                observed_source=observed_source,
                reference_source=reference_source,
                is_reference_authenticated=is_auth,
                reference_artifact_hash=ref_hash,
                discrepancies=[
                    DiscrepancyRecord(
                        symbol=symbol,
                        trade_date=date.today(),
                        field="dataset_empty",
                        field_type="SCHEMA",
                        observed_value=len(observed_df),
                        reference_value=len(ref_data),
                        severity="ERROR",
                        description="Observed or reference dataset is completely empty",
                    )
                ],
                reconciliation_notes=["Evaluation aborted: Empty input dataset"],
            )

        # Normalize trade_date to python date
        obs = observed_df.copy()
        obs["trade_date"] = pd.to_datetime(obs["trade_date"]).dt.date
        ref = ref_data.copy()
        ref["trade_date"] = pd.to_datetime(ref["trade_date"]).dt.date

        # Check for duplicates in date index
        if obs["trade_date"].duplicated().any():
            dup_dates = obs["trade_date"][obs["trade_date"].duplicated()].tolist()
            discrepancies.append(
                DiscrepancyRecord(
                    symbol=symbol,
                    trade_date=dup_dates[0],
                    field="duplicate_dates_observed",
                    field_type="SCHEMA",
                    observed_value=len(dup_dates),
                    reference_value=0,
                    severity="ERROR",
                    description=f"Duplicate dates detected in observed dataset: {dup_dates}",
                )
            )

        if ref["trade_date"].duplicated().any():
            dup_dates_ref = ref["trade_date"][ref["trade_date"].duplicated()].tolist()
            discrepancies.append(
                DiscrepancyRecord(
                    symbol=symbol,
                    trade_date=dup_dates_ref[0],
                    field="duplicate_dates_reference",
                    field_type="SCHEMA",
                    observed_value=0,
                    reference_value=len(dup_dates_ref),
                    severity="ERROR",
                    description=f"Duplicate dates detected in reference dataset: {dup_dates_ref}",
                )
            )

        obs.set_index("trade_date", inplace=True)
        ref.set_index("trade_date", inplace=True)

        common_dates = sorted(set(obs.index).intersection(set(ref.index)))
        missing_in_obs = set(ref.index) - set(obs.index)
        extra_in_obs = set(obs.index) - set(ref.index)

        price_checks = 0
        price_matches = 0
        price_mismatches = 0
        volume_checks = 0
        volume_matches = 0
        volume_mismatches = 0

        if not common_dates:
            discrepancies.append(
                DiscrepancyRecord(
                    symbol=symbol,
                    trade_date=date.today(),
                    field="calendar_alignment",
                    field_type="CALENDAR",
                    observed_value=len(obs),
                    reference_value=len(ref),
                    severity="ERROR",
                    description=f"Zero overlapping trading sessions between observed ({observed_source}) and reference ({reference_source})",
                )
            )
            notes.append("No overlapping calendar trading dates found between datasets.")

        if missing_in_obs:
            notes.append(f"Missing {len(missing_in_obs)} dates present in reference.")
            for d in sorted(missing_in_obs):
                discrepancies.append(
                    DiscrepancyRecord(
                        symbol=symbol,
                        trade_date=d,
                        field="trade_date_presence",
                        field_type="CALENDAR",
                        observed_value="MISSING",
                        reference_value="PRESENT",
                        severity="WARNING",
                        description=f"Session {d} present in reference ({reference_source}) but missing in observed data",
                    )
                )

        if extra_in_obs:
            notes.append(
                f"Observed data contains {len(extra_in_obs)} dates absent in reference ({reference_source})."
            )

        for d in common_dates:
            row_obs = obs.loc[d]
            row_ref = ref.loc[d]

            # If duplicated index, take first
            if isinstance(row_obs, pd.DataFrame):
                row_obs = row_obs.iloc[0]
            if isinstance(row_ref, pd.DataFrame):
                row_ref = row_ref.iloc[0]

            # 1. Price fields like-for-like comparison
            for field_name in ["open", "high", "low", "close"]:
                if field_name in row_obs and field_name in row_ref:
                    price_checks += 1
                    v_obs = float(row_obs[field_name])
                    v_ref = float(row_ref[field_name])
                    diff = abs(v_obs - v_ref)
                    pct_diff = (diff / v_ref) * 100.0 if v_ref != 0 else 0.0

                    if pct_diff <= self.price_tolerance_pct:
                        price_matches += 1
                    else:
                        price_mismatches += 1
                        discrepancies.append(
                            DiscrepancyRecord(
                                symbol=symbol,
                                trade_date=d,
                                field=field_name,
                                field_type="PRICE",
                                observed_value=v_obs,
                                reference_value=v_ref,
                                difference=diff,
                                pct_difference=pct_diff,
                                severity="ERROR" if pct_diff > 2.0 else "WARNING",
                                description=(
                                    f"{field_name.upper()} mismatch: obs={v_obs:.2f}, "
                                    f"ref={v_ref:.2f} ({pct_diff:.2f}% diff exceeds {self.price_tolerance_pct}% tolerance)"
                                ),
                            )
                        )

            # 2. Volume like-for-like comparison (if enabled)
            if self.check_volume and "volume" in row_obs and "volume" in row_ref:
                volume_checks += 1
                vol_obs = float(row_obs["volume"])
                vol_ref = float(row_ref["volume"])
                vol_diff = abs(vol_obs - vol_ref)
                vol_pct_diff = (vol_diff / vol_ref) * 100.0 if vol_ref != 0 else 0.0

                if (
                    self.volume_tolerance_pct is None
                    or vol_pct_diff <= self.volume_tolerance_pct
                    or vol_diff == 0
                ):
                    volume_matches += 1
                else:
                    volume_mismatches += 1
                    discrepancies.append(
                        DiscrepancyRecord(
                            symbol=symbol,
                            trade_date=d,
                            field="volume",
                            field_type="VOLUME",
                            observed_value=int(vol_obs),
                            reference_value=int(vol_ref),
                            difference=vol_diff,
                            pct_difference=vol_pct_diff,
                            severity="WARNING",
                            description=(
                                f"VOLUME mismatch: obs={int(vol_obs):,}, "
                                f"ref={int(vol_ref):,} ({vol_pct_diff:.2f}% diff exceeds {self.volume_tolerance_pct}% tolerance)"
                            ),
                        )
                    )

        min_d = min(common_dates) if common_dates else date.today()
        max_d = max(common_dates) if common_dates else date.today()

        passed = len(discrepancies) == 0 and len(common_dates) > 0

        if not passed:
            trust_status = DataTrustStatus.DISCREPANCY
        elif not is_auth:
            trust_status = DataTrustStatus.UNRESOLVED
            notes.append(
                "Reference dataset lacks independent cryptographic authentication or is unverified. "
                "Data trust status set to UNRESOLVED."
            )
        else:
            trust_status = DataTrustStatus.VALIDATED

        notes.append(
            f"Evaluated {len(common_dates)} overlapping sessions between {min_d} and {max_d}. "
            f"Price matches: {price_matches}/{price_checks}. Volume matches: {volume_matches}/{volume_checks}. "
            f"Discrepancies: {len(discrepancies)}."
        )

        return ReconciliationReport(
            symbol=symbol,
            sample_start=min_d,
            sample_end=max_d,
            total_bars_evaluated=len(common_dates),
            tolerance_pct=self.price_tolerance_pct,
            passed=passed,
            trust_status=trust_status,
            observed_source=observed_source,
            reference_source=reference_source,
            is_reference_authenticated=is_auth,
            reference_artifact_hash=ref_hash,
            price_checks_count=price_checks,
            price_matches_count=price_matches,
            price_mismatches_count=price_mismatches,
            volume_checks_count=volume_checks,
            volume_matches_count=volume_matches,
            volume_mismatches_count=volume_mismatches,
            missing_in_observed_count=len(missing_in_obs),
            extra_in_observed_count=len(extra_in_obs),
            discrepancies=discrepancies,
            reconciliation_notes=notes,
        )

    def reconcile_corporate_action_adjusted_series(
        self,
        raw_bars: pd.DataFrame,
        corporate_actions: list[CorporateActionEvent],
        provider_adj_close: pd.Series,
        symbol: str,
    ) -> ReconciliationReport:
        """Verify internal backward adjustment against provider-supplied adjusted close series."""
        adjuster = CorporateActionAdjuster()
        adjusted_df = adjuster.derive_adjusted_series(raw_bars, corporate_actions)

        comparison_df = pd.DataFrame(
            {
                "trade_date": adjusted_df["trade_date"],
                "our_adj_close": adjusted_df["adj_close"],
                "provider_adj_close": provider_adj_close.values,
            }
        )

        discrepancies: list[DiscrepancyRecord] = []
        for _, row in comparison_df.iterrows():
            t_date = row["trade_date"]
            v_our = float(row["our_adj_close"])
            v_prov = float(row["provider_adj_close"])
            diff = abs(v_our - v_prov)
            pct_diff = (diff / v_prov) * 100.0 if v_prov != 0 else 0.0

            if pct_diff > self.price_tolerance_pct:
                discrepancies.append(
                    DiscrepancyRecord(
                        symbol=symbol,
                        trade_date=t_date,
                        field="adj_close",
                        field_type="PRICE",
                        observed_value=v_our,
                        reference_value=v_prov,
                        difference=diff,
                        pct_difference=pct_diff,
                        severity="WARNING",
                        description=f"Adjusted close mismatch on {t_date}: our={v_our:.2f}, provider={v_prov:.2f} ({pct_diff:.2f}%)",
                    )
                )

        dates = comparison_df["trade_date"].tolist()
        min_d = min(dates) if dates else date.today()
        max_d = max(dates) if dates else date.today()

        passed = len(discrepancies) == 0
        trust_status = DataTrustStatus.NOT_CHECKED if passed else DataTrustStatus.DISCREPANCY

        return ReconciliationReport(
            symbol=symbol,
            sample_start=min_d,
            sample_end=max_d,
            total_bars_evaluated=len(comparison_df),
            tolerance_pct=self.price_tolerance_pct,
            passed=passed,
            trust_status=trust_status,
            observed_source="INTERNAL_ADJUSTER",
            reference_source="PROVIDER_ADJ_CLOSE",
            price_checks_count=len(comparison_df),
            price_matches_count=len(comparison_df) - len(discrepancies),
            price_mismatches_count=len(discrepancies),
            discrepancies=discrepancies,
            reconciliation_notes=[
                f"Compared {len(comparison_df)} adjusted close sessions. Discrepancies: {len(discrepancies)}. "
                "Internal cross-check only: Trust status preserved as NOT_CHECKED."
            ],
        )


def load_reference_artifact(
    symbol: str,
    reference_dir: str | None = None,
) -> ExchangeReferenceArtifact | None:
    """Load an exchange reference dataset artifact and its provenance manifest if present on disk."""
    import json
    from pathlib import Path

    base_dir = Path(reference_dir or "data/reference")
    target_csv = base_dir / f"{symbol.lower()}_bhavcopy_jan2024.csv"
    if not target_csv.exists():
        return None

    manifest_path = base_dir / "manifest.json"
    manifest_meta: dict[str, Any] = {}
    if manifest_path.exists():
        try:
            with open(manifest_path, encoding="utf-8") as f:
                manifest_meta = json.load(f).get(target_csv.name, {})
        except Exception:
            manifest_meta = {}

    df = pd.read_csv(target_csv)
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date

    adj_basis = (
        str(df["adjustment_basis"].iloc[0])
        if "adjustment_basis" in df.columns
        else "UNADJUSTED_FLOOR"
    )

    return ExchangeReferenceArtifact(
        symbol=symbol.upper(),
        exchange=manifest_meta.get("exchange", "NSE"),
        source_name=manifest_meta.get("source_name", "OFFICIAL_NSE_BHAVCOPY"),
        source_url=manifest_meta.get("source_url"),
        retrieval_timestamp=manifest_meta.get("retrieval_timestamp"),
        file_path=str(target_csv),
        sha256_hash=manifest_meta.get("sha256"),
        adjustment_basis=adj_basis,
        is_authenticated=bool(manifest_meta.get("is_authenticated", False)),
        verification_status=manifest_meta.get("verification_status", "UNVERIFIED"),
        provenance_notes=manifest_meta.get("provenance_notes", ""),
        data=df,
    )
