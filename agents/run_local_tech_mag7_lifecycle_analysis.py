from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.run_tech_mag7_lifecycle_analysis import lifecycle_metrics, matched_records


MODEL_NAME = "gpt-5.5-medium"
ANALYSIS_DATE = "2026-06-07"
OUT_DIR = ROOT / "analysis" / f"{MODEL_NAME}-{ANALYSIS_DATE}"


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) + "\n")


def rounded(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 6)
    return value


def period_count(periods: list[dict[str, Any]]) -> int:
    return len(periods or [])


def first_point(metrics: dict[str, Any]) -> dict[str, Any] | None:
    daily = metrics.get("daily_estimates") or []
    return daily[0] if daily else None


def worst_before_first_profit(metrics: dict[str, Any], first_profit_date: str | None) -> dict[str, Any] | None:
    daily = metrics.get("daily_estimates") or []
    if not daily:
        return None
    candidates = [row for row in daily if not first_profit_date or row["date"] <= first_profit_date]
    scored = [
        row
        for row in candidates
        if row.get("estimated_profit_best_intraday") is not None
    ]
    if not scored:
        return None
    worst = min(scored, key=lambda row: row["estimated_profit_best_intraday"])
    return {
        "date": worst["date"],
        "estimated_profit_best_intraday": rounded(worst["estimated_profit_best_intraday"]),
        "estimated_intrinsic_best_intraday": rounded(worst["estimated_intrinsic_best_intraday"]),
    }


def classify_path_before_profit(metrics: dict[str, Any]) -> dict[str, Any]:
    profit = metrics["profit_opportunity_metrics"]
    first_profit = profit.get("first_profitable_intraday_date") or profit.get("first_profitable_close_date")
    entry = first_point(metrics)
    worst = worst_before_first_profit(metrics, first_profit)

    if not entry:
        label = "unobserved"
        explanation = "No daily OHLCV rows were available to estimate the path."
    elif not first_profit:
        label = "no_profitable_intrinsic_opportunity_observed"
        explanation = "The intrinsic-value estimate did not exceed the reported entry premium in the available window."
    elif worst and worst.get("estimated_profit_best_intraday") is not None and worst["estimated_profit_best_intraday"] < 0:
        label = "lost_value_before_improving"
        explanation = "The intrinsic-value estimate was below entry premium before a later profitable opportunity appeared."
    else:
        label = "steady_or_improving_before_profit"
        explanation = "The available intrinsic-value path did not show a material negative estimate before first profit."

    return {
        "classification": label,
        "first_profitable_intraday_date": first_profit,
        "entry_date": entry.get("date") if entry else None,
        "worst_observed_before_first_profit": worst,
        "explanation": explanation,
    }


def compact_metrics(metrics: dict[str, Any]) -> dict[str, Any]:
    profit = metrics["profit_opportunity_metrics"]
    return {
        "data_window": metrics["data_window"],
        "option_structure": metrics["option_structure"],
        "premium_per_share": rounded(profit.get("premium_per_share")),
        "entry_underlying_close": rounded(profit.get("entry_underlying_close")),
        "close_profitable_day_count": profit["close_profitable_day_count"],
        "intraday_profitable_day_count": profit["intraday_profitable_day_count"],
        "close_profitable_period_count": period_count(profit["close_profitable_periods"]),
        "intraday_profitable_period_count": period_count(profit["intraday_profitable_periods"]),
        "first_profitable_close_date": profit["first_profitable_close_date"],
        "first_profitable_intraday_date": profit["first_profitable_intraday_date"],
        "close_profitable_periods": profit["close_profitable_periods"],
        "intraday_profitable_periods": profit["intraday_profitable_periods"],
        "max_estimated_intrinsic_close": profit["max_estimated_intrinsic_close"],
        "max_estimated_intrinsic_best_intraday": profit["max_estimated_intrinsic_best_intraday"],
        "max_estimated_profit_close": profit["max_estimated_profit_close"],
        "max_estimated_profit_best_intraday": profit["max_estimated_profit_best_intraday"],
        "stop_loss_candidates": metrics["stop_loss_candidates"],
        "data_limitations": metrics["data_limitations"],
    }


def stop_loss_framework(metrics: dict[str, Any]) -> dict[str, Any]:
    structure = metrics.get("option_structure") or {}
    profit = metrics["profit_opportunity_metrics"]
    premium = profit.get("premium_per_share")
    framework = {
        "primary_rule": "Use actual option marks when available; a typical review/exit trigger would be a 50% loss on contract premium for defined-risk long premium trades.",
        "intrinsic_only_limitation": "With only underlying OHLCV, this analysis cannot know whether the option mark actually hit the stop because time value and implied volatility are missing.",
        "underlying_confirmation_rule": "For calls, review after a decisive break below the trade-date support/entry reference; for puts, review after a decisive break above it.",
        "position_sizing_note": "For vertical spreads or long premium, max planned loss should be set before entry and sized so a full premium loss is tolerable in the research framework.",
    }
    if premium is not None:
        framework["premium_stop_threshold_per_share"] = round(float(premium) * 0.5, 6)
    if structure.get("kind") == "vertical_spread":
        framework["spread_specific_note"] = "For spreads, monitor percentage of debit paid and distance to short strike; intrinsic estimates may stay muted until late in the lifecycle."
    return framework


def analyze_record(record: dict[str, Any], source_path: Path) -> dict[str, Any]:
    metrics = lifecycle_metrics(record)
    profit = metrics["profit_opportunity_metrics"]
    profitable = profit["intraday_profitable_day_count"] > 0 or profit["close_profitable_day_count"] > 0
    path = classify_path_before_profit(metrics)

    return {
        "generated_at": iso_now(),
        "agent": {
            "role": "financial_derivatives_trade_analysis_agent",
            "model": MODEL_NAME,
            "execution": "local Codex session, no OpenAI API call",
        },
        "source_record": str(source_path.relative_to(ROOT)),
        "trade_key": metrics["trade_key"],
        "ticker": metrics["ticker"],
        "sector_tags": metrics["sector_tags"],
        "method_note": (
            "Actual historical option marks are not available in the record. "
            "This analysis estimates intrinsic-value opportunities from daily underlying OHLCV plus the reported entry premium."
        ),
        "answers": {
            "eventually_had_profitable_intrinsic_value_opportunity": profitable,
            "profitable_opportunity_basis": "best intraday intrinsic estimate and close intrinsic estimate from underlying OHLCV",
            "lost_value_or_remained_steady_before_improving": path,
            "possible_profitable_exit_points": {
                "close_profitable_days": profit["close_profitable_day_count"],
                "intraday_profitable_days": profit["intraday_profitable_day_count"],
                "close_contiguous_periods": period_count(profit["close_profitable_periods"]),
                "intraday_contiguous_periods": period_count(profit["intraday_profitable_periods"]),
                "first_profitable_close_date": profit["first_profitable_close_date"],
                "first_profitable_intraday_date": profit["first_profitable_intraday_date"],
            },
            "reasonable_stop_loss_framework": stop_loss_framework(metrics),
        },
        "deterministic_lifecycle_metrics": compact_metrics(metrics),
        "interpretation": {
            "summary": record_summary(metrics, profitable, path),
            "caveats": [
                "No option OHLC, bid/ask, implied volatility, Greeks, volume, or open-interest path is present.",
                "Intrinsic value can understate a live option's market value before expiry.",
                "Future-expiry records are evaluated only through the latest available underlying OHLCV row.",
            ],
        },
    }


def record_summary(metrics: dict[str, Any], profitable: bool, path: dict[str, Any]) -> str:
    profit = metrics["profit_opportunity_metrics"]
    ticker = metrics.get("ticker")
    if profitable:
        first = profit.get("first_profitable_intraday_date") or profit.get("first_profitable_close_date")
        max_profit = profit.get("max_estimated_profit_best_intraday") or profit.get("max_estimated_profit_close")
        max_text = f" Max estimated intrinsic profit per share was {max_profit}." if max_profit else ""
        return (
            f"{ticker} showed at least one profitable intrinsic-value opportunity in the available window, "
            f"first observed on {first}. The pre-profit path was classified as {path['classification']}."
            f"{max_text}"
        )
    return (
        f"{ticker} did not show a profitable intrinsic-value opportunity above the reported premium in the available window. "
        f"The path was classified as {path['classification']}."
    )


def base_case(record_count: int) -> dict[str, Any]:
    return {
        "generated_at": iso_now(),
        "agent": {
            "role": "financial_derivatives_trade_analysis_agent",
            "model": MODEL_NAME,
            "execution": "local Codex session, no OpenAI API call",
        },
        "requested_analysis": {
            "scope": "All canonical trade records whose sector.tags include tech or mag7.",
            "record_count": record_count,
            "core_questions": [
                "Did the contract have any profitable opportunity during its life?",
                "When did that opportunity first appear?",
                "Did the estimated value decline or remain steady before improving?",
                "How many profitable days and contiguous exit windows existed?",
                "What stop-loss framework would have been reasonable?",
            ],
        },
        "soundness_assessment": {
            "overall": "The question set is directionally sound because options outcomes are path-dependent and should not be judged only by expiry payoff.",
            "strong_points": [
                "It evaluates trade manageability during the holding window.",
                "It looks for feasible exit opportunities rather than only terminal payoff.",
                "It separates profit occurrence, timing, persistence, and risk control.",
            ],
            "main_limitation": (
                "The current dataset does not include actual historical option marks, IV, Greeks, bid/ask, volume, or open interest. "
                "Therefore the analysis can estimate intrinsic-value opportunities, but cannot reconstruct exact option mark-to-market P/L."
            ),
        },
        "available_data_can_answer": [
            "Daily underlying OHLCV from trade date through expiry or latest available date.",
            "Intrinsic value at close and best intraday underlying price for supported single-option and vertical-spread structures.",
            "Counts of estimated profitable days and contiguous profitable periods.",
            "First observed intrinsic-value profitability date and max estimated intrinsic-value opportunity.",
        ],
        "available_data_cannot_answer": [
            "Actual option contract mark, fill, bid/ask spread, or executable exit price.",
            "Changes in implied volatility and time value.",
            "Greek exposures and Greek-driven P/L attribution.",
            "Intraday sequencing of high/low prices or whether an exit order would actually fill.",
        ],
        "additional_metrics_recommended": [
            "Actual option OHLC or end-of-day marks.",
            "Implied volatility path.",
            "Delta, gamma, theta, and vega over the trade lifecycle.",
            "Bid/ask spread and liquidity history.",
            "Option volume and open-interest path.",
            "Maximum adverse excursion and maximum favorable excursion.",
            "Days-to-first-profit and days-to-maximum-profit.",
            "Hold-time distribution by setup, sector tag, expiry tenor, and moneyness.",
            "Defined stop-loss and take-profit rule backtests.",
        ],
    }


def post_analysis(record_artifacts: list[dict[str, Any]], errors: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(record_artifacts)
    profitable = [
        item for item in record_artifacts
        if item["answers"]["eventually_had_profitable_intrinsic_value_opportunity"]
    ]
    complete = [
        item for item in record_artifacts
        if item["deterministic_lifecycle_metrics"]["data_window"].get("complete_through_expiry")
    ]
    tags = Counter(tag for item in record_artifacts for tag in item["sector_tags"])
    option_kinds = Counter(
        item["deterministic_lifecycle_metrics"]["option_structure"].get("kind")
        for item in record_artifacts
    )
    path_classes = Counter(
        item["answers"]["lost_value_or_remained_steady_before_improving"]["classification"]
        for item in record_artifacts
    )
    profitable_days = [
        item["answers"]["possible_profitable_exit_points"]["intraday_profitable_days"]
        for item in record_artifacts
    ]
    period_counts = [
        item["answers"]["possible_profitable_exit_points"]["intraday_contiguous_periods"]
        for item in record_artifacts
    ]

    return {
        "generated_at": iso_now(),
        "agent": {
            "role": "financial_derivatives_trade_analysis_agent",
            "model": MODEL_NAME,
            "execution": "local Codex session, no OpenAI API call",
        },
        "batch_results": {
            "records_analyzed": total,
            "errors": len(errors),
            "records_complete_through_expiry": len(complete),
            "records_with_profitable_intrinsic_value_opportunity": len(profitable),
            "records_without_profitable_intrinsic_value_opportunity": total - len(profitable),
            "sector_tag_counts": dict(tags),
            "option_structure_counts": dict(option_kinds),
            "path_before_profit_counts": dict(path_classes),
            "average_intraday_profitable_days": round(sum(profitable_days) / total, 4) if total else None,
            "average_intraday_profitable_periods": round(sum(period_counts) / total, 4) if total else None,
        },
        "what_was_learned": [
            "The batch can identify whether the underlying path created intrinsic-value exit opportunities before expiry or latest available data.",
            "Profitable-day counts and contiguous-period counts are more useful than expiry-only payoff because they describe whether a trader had multiple chances or only a narrow window.",
            "Several records remain limited by missing actual option marks, meaning time value, IV expansion/compression, and liquidity cannot be evaluated from this dataset alone.",
            "Future-expiry trades should be revisited after expiry because current lifecycle windows stop at the latest available OHLCV date.",
        ],
        "research_and_process_recommendations": [
            "Add historical option marks or option OHLC so the analysis can compare intrinsic-value opportunity against actual executable contract value.",
            "Track days-to-first-profit, days-to-maximum-profit, maximum adverse excursion, and maximum favorable excursion for each contract.",
            "Evaluate stop-loss and take-profit rules by setup type, option tenor, moneyness, sector tag, and liquidity regime.",
            "Separate trades with many profitable exit days from trades with brief single-window opportunities; the latter require tighter execution discipline.",
            "Use this output as a research dataset and trade-evaluation framework, not personalized investment advice.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run local deterministic tech/mag7 lifecycle analysis without OpenAI API calls.")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output-dir", default=str(OUT_DIR))
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    records_dir = out_dir / "records"
    paths = matched_records(args.limit)
    started_at = iso_now()

    write_json(out_dir / "base_case_analysis.json", base_case(len(paths)))

    artifacts: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for path in paths:
        try:
            record = load_json(path)
            artifact = analyze_record(record, path)
            out_path = records_dir / f"{path.stem}.json"
            write_json(out_path, artifact)
            artifacts.append(artifact)
            summaries.append(
                {
                    "trade_key": artifact["trade_key"],
                    "ticker": artifact["ticker"],
                    "sector_tags": artifact["sector_tags"],
                    "profitable_intrinsic_value_opportunity": artifact["answers"]["eventually_had_profitable_intrinsic_value_opportunity"],
                    "intraday_profitable_days": artifact["answers"]["possible_profitable_exit_points"]["intraday_profitable_days"],
                    "intraday_profitable_periods": artifact["answers"]["possible_profitable_exit_points"]["intraday_contiguous_periods"],
                    "complete_through_expiry": artifact["deterministic_lifecycle_metrics"]["data_window"].get("complete_through_expiry"),
                    "output": str(out_path.relative_to(ROOT)),
                }
            )
        except Exception as exc:
            errors.append({"record": str(path.relative_to(ROOT)), "error": str(exc)})

    write_json(out_dir / "post_analysis.json", post_analysis(artifacts, errors))
    manifest = {
        "generated_at": iso_now(),
        "started_at": started_at,
        "analysis_dir": str(out_dir.relative_to(ROOT)) if out_dir.is_relative_to(ROOT) else str(out_dir),
        "agent": {
            "role": "financial_derivatives_trade_analysis_agent",
            "model": MODEL_NAME,
            "execution": "local Codex session, no OpenAI API call",
        },
        "matching_filters": {"sector.tags_any": ["tech", "mag7"]},
        "counts": {
            "matching_trade_records": len(paths),
            "record_files_created": len(artifacts),
            "errors": len(errors),
        },
        "output_paths": {
            "base_case_analysis": str((out_dir / "base_case_analysis.json").relative_to(ROOT)),
            "records_dir": str(records_dir.relative_to(ROOT)),
            "post_analysis": str((out_dir / "post_analysis.json").relative_to(ROOT)),
            "manifest": str((out_dir / "manifest.json").relative_to(ROOT)),
        },
        "record_summaries": summaries,
        "errors": errors,
    }
    write_json(out_dir / "manifest.json", manifest)
    print(json.dumps(manifest["counts"], indent=2, sort_keys=True))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
