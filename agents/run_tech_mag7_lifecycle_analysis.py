from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


AGENT_PATH = ROOT / "agents" / "derivatives_trade_analyst.agent.json"
STATUS_PATH = ROOT / "results" / "job_status" / "tech_mag7_lifecycle_analysis.json"
LOCK_PATH = ROOT / "results" / "job_status" / "tech_mag7_lifecycle_analysis.lock"


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def today_text() -> str:
    return datetime.now(UTC).date().isoformat()


def safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", value).strip("-")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) + "\n")


def selected_trade(record: dict[str, Any]) -> dict[str, Any] | None:
    trades = record.get("trades") or []
    role_rank = {"rolled_to_trade": 0, "primary_open_trade": 1}
    ranked = sorted(
        [trade for trade in trades if isinstance(trade, dict)],
        key=lambda trade: role_rank.get(str(trade.get("role")), 99),
    )
    return ranked[0] if ranked else None


def expiry_from_instrument(instrument: dict[str, Any]) -> str | None:
    expiry = instrument.get("expiration_date")
    if expiry:
        return str(expiry).split("T")[0]
    expiries = [str(item).split("T")[0] for item in instrument.get("expiration_dates") or [] if item]
    return min(expiries) if expiries else None


def option_structure(trade: dict[str, Any] | None) -> dict[str, Any]:
    if not trade:
        return {"kind": "unsupported", "reason": "No trade leg available."}
    instrument = trade.get("instrument") or {}
    expiry = expiry_from_instrument(instrument)
    premium = trade.get("price_per_share")
    if premium is None and trade.get("price_per_contract") is not None:
        premium = float(trade["price_per_contract"]) / 100.0

    if instrument.get("strike") is not None and instrument.get("type") in {"call", "put"}:
        return {
            "kind": "single",
            "option_type": instrument["type"],
            "strike": float(instrument["strike"]),
            "expiry_date": expiry,
            "premium_per_share": premium,
            "role": trade.get("role"),
            "instrument": instrument,
        }

    long_leg = instrument.get("long_leg")
    short_leg = instrument.get("short_leg")
    if isinstance(long_leg, dict) and isinstance(short_leg, dict):
        long_type = long_leg.get("type")
        short_type = short_leg.get("type")
        if long_type == short_type and long_leg.get("strike") is not None and short_leg.get("strike") is not None:
            return {
                "kind": "vertical_spread",
                "option_type": long_type,
                "long_strike": float(long_leg["strike"]),
                "short_strike": float(short_leg["strike"]),
                "width": abs(float(short_leg["strike"]) - float(long_leg["strike"])),
                "expiry_date": expiry,
                "premium_per_share": premium,
                "role": trade.get("role"),
                "instrument": instrument,
            }

    return {
        "kind": "unsupported",
        "reason": "Option structure is not a single option or supported vertical spread.",
        "expiry_date": expiry,
        "premium_per_share": premium,
        "role": trade.get("role"),
        "instrument": instrument,
    }


def intrinsic_value(structure: dict[str, Any], price: float) -> float | None:
    kind = structure.get("kind")
    option_type = structure.get("option_type")
    if kind == "single":
        strike = structure["strike"]
        if option_type == "call":
            return max(price - strike, 0.0)
        if option_type == "put":
            return max(strike - price, 0.0)
    if kind == "vertical_spread":
        long_strike = structure["long_strike"]
        short_strike = structure["short_strike"]
        if option_type == "call":
            return max(price - long_strike, 0.0) - max(price - short_strike, 0.0)
        if option_type == "put":
            return max(long_strike - price, 0.0) - max(short_strike - price, 0.0)
    return None


def best_intraday_price(structure: dict[str, Any], row: dict[str, Any]) -> float | None:
    option_type = structure.get("option_type")
    if option_type == "call":
        return row.get("high")
    if option_type == "put":
        return row.get("low")
    return None


def contiguous_periods(days: list[str]) -> list[dict[str, Any]]:
    if not days:
        return []
    parsed = [date.fromisoformat(day) for day in days]
    periods = []
    start = prev = parsed[0]
    count = 1
    for day in parsed[1:]:
        if (day - prev).days <= 3:
            prev = day
            count += 1
            continue
        periods.append({"start": start.isoformat(), "end": prev.isoformat(), "trading_days": count})
        start = prev = day
        count = 1
    periods.append({"start": start.isoformat(), "end": prev.isoformat(), "trading_days": count})
    return periods


def lifecycle_metrics(record: dict[str, Any]) -> dict[str, Any]:
    trade = selected_trade(record)
    structure = option_structure(trade)
    ohlcv = ((record.get("post_trade") or {}).get("price_action") or {}).get("ohlcv_trade_to_expiry") or {}
    rows = ohlcv.get("rows") or []
    premium = structure.get("premium_per_share")
    daily = []
    close_profitable_days = []
    intraday_profitable_days = []
    max_close_profit = None
    max_intraday_profit = None
    max_close_value = None
    max_intraday_value = None
    first_profitable_close = None
    first_profitable_intraday = None

    for row in rows:
        close = row.get("close")
        if close is None:
            continue
        close_value = intrinsic_value(structure, float(close))
        best_price = best_intraday_price(structure, row)
        intraday_value = intrinsic_value(structure, float(best_price)) if best_price is not None else None
        close_profit = close_value - premium if close_value is not None and premium is not None else None
        intraday_profit = intraday_value - premium if intraday_value is not None and premium is not None else None

        point = {
            "date": row["date"],
            "underlying_close": close,
            "estimated_intrinsic_close": close_value,
            "estimated_intrinsic_best_intraday": intraday_value,
            "estimated_profit_close": close_profit,
            "estimated_profit_best_intraday": intraday_profit,
        }
        daily.append(point)

        if close_value is not None and (max_close_value is None or close_value > max_close_value["value"]):
            max_close_value = {"date": row["date"], "value": round(close_value, 6)}
        if intraday_value is not None and (max_intraday_value is None or intraday_value > max_intraday_value["value"]):
            max_intraday_value = {"date": row["date"], "value": round(intraday_value, 6)}
        if close_profit is not None and (max_close_profit is None or close_profit > max_close_profit["profit_per_share"]):
            max_close_profit = {"date": row["date"], "profit_per_share": round(close_profit, 6)}
        if intraday_profit is not None and (
            max_intraday_profit is None or intraday_profit > max_intraday_profit["profit_per_share"]
        ):
            max_intraday_profit = {"date": row["date"], "profit_per_share": round(intraday_profit, 6)}
        if close_profit is not None and close_profit > 0:
            close_profitable_days.append(row["date"])
            first_profitable_close = first_profitable_close or row["date"]
        if intraday_profit is not None and intraday_profit > 0:
            intraday_profitable_days.append(row["date"])
            first_profitable_intraday = first_profitable_intraday or row["date"]

    entry_close = rows[0].get("close") if rows else None
    stop_loss_candidates: dict[str, Any] = {
        "contract_mark_stop_loss": "Not directly observable: historical daily option marks are not available in the record.",
        "premium_risk_stop": None,
        "underlying_adverse_move_stop": None,
    }
    if premium is not None:
        stop_loss_candidates["premium_risk_stop"] = {
            "rule": "Review/exit if estimated or observed contract value falls 50% below entry premium.",
            "contract_value_threshold": round(float(premium) * 0.5, 6),
            "limitation": "Requires actual option marks for precise execution; intrinsic-only estimates can understate option value before expiry.",
        }
    if entry_close is not None and structure.get("option_type") in {"call", "put"}:
        adverse = float(entry_close) * (0.93 if structure["option_type"] == "call" else 1.07)
        stop_loss_candidates["underlying_adverse_move_stop"] = {
            "rule": "Retrospective 7% adverse underlying move from trade-date close.",
            "level": round(adverse, 6),
            "basis": "underlying close",
        }

    return {
        "trade_key": record.get("trade_key"),
        "ticker": record.get("ticker"),
        "sector_tags": (record.get("sector") or {}).get("tags") or [],
        "selected_trade": trade,
        "option_structure": structure,
        "data_window": {
            "row_count": len(rows),
            "trade_date": ohlcv.get("trade_date"),
            "expiry_date": ohlcv.get("expiry_date") or structure.get("expiry_date"),
            "data_start": ohlcv.get("data_start"),
            "data_end": ohlcv.get("data_end"),
            "complete_through_expiry": ohlcv.get("complete_through_expiry"),
            "limitations": ohlcv.get("limitations") or [],
        },
        "profit_opportunity_metrics": {
            "entry_underlying_close": entry_close,
            "premium_per_share": premium,
            "close_profitable_day_count": len(close_profitable_days),
            "intraday_profitable_day_count": len(intraday_profitable_days),
            "close_profitable_periods": contiguous_periods(close_profitable_days),
            "intraday_profitable_periods": contiguous_periods(intraday_profitable_days),
            "first_profitable_close_date": first_profitable_close,
            "first_profitable_intraday_date": first_profitable_intraday,
            "max_estimated_intrinsic_close": max_close_value,
            "max_estimated_intrinsic_best_intraday": max_intraday_value,
            "max_estimated_profit_close": max_close_profit,
            "max_estimated_profit_best_intraday": max_intraday_profit,
        },
        "stop_loss_candidates": stop_loss_candidates,
        "daily_estimates": daily,
        "data_limitations": [
            "Historical daily option contract marks are not available; intrinsic-value estimates use underlying OHLCV and reported premium.",
            "Before expiry, intrinsic value can materially understate option value because time value and implied volatility are omitted.",
        ],
    }


def compact_record_context(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "ticker": record.get("ticker"),
        "sector": record.get("sector"),
        "trade_key": record.get("trade_key"),
        "trades": record.get("trades"),
        "primary_trade_date": record.get("primary_trade_date"),
        "pre_trade_analysis": record.get("pre_trade_analysis"),
        "underlying": record.get("underlying"),
        "video_release_date": record.get("video_release_date"),
        "snapshot_limitations": record.get("snapshot_limitations"),
    }


def response_json(
    client: Any,
    model: str,
    system: str,
    payload: dict[str, Any],
    *,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "model": model,
        "input": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, indent=2, ensure_ascii=False)},
        ],
    }
    if reasoning_effort:
        request["reasoning"] = {"effort": reasoning_effort}
    response = client.responses.create(**request)
    return json.loads(response.output_text)


def base_case_prompt(agent: dict[str, Any]) -> str:
    return (
        "You are the OpenAI derivatives_trade_analyst agent. "
        "Evaluate the user's proposed analysis design for options trade lifecycle analysis. "
        "Return only valid JSON. Do not provide investment advice."
    )


def record_prompt(agent: dict[str, Any]) -> str:
    return (
        "You are the OpenAI derivatives_trade_analyst agent. Analyze this one options trade lifecycle. "
        "Use the deterministic lifecycle metrics as the primary numerical evidence. "
        "Do not pretend to have daily option contract prices; distinguish intrinsic-value opportunity from actual option mark-to-market. "
        "Answer whether the contract had profitable exit opportunities, when they occurred, how many there were, whether value appeared to stagnate or decline before improving, and what retrospective stop-loss framework would have been reasonable. "
        "Return only valid JSON."
    )


def post_case_prompt(agent: dict[str, Any]) -> str:
    return (
        "You are the OpenAI derivatives_trade_analyst agent. Synthesize the completed batch of tech/mag7 options lifecycle analyses. "
        "Return only valid JSON. Give process and research recommendations, not personalized investment advice."
    )


def matched_records(limit: int | None) -> list[Path]:
    paths = []
    for path in sorted((ROOT / "results" / "trades").glob("*.json")):
        record = load_json(path)
        tags = set((record.get("sector") or {}).get("tags") or [])
        if tags & {"tech", "mag7"}:
            paths.append(path)
    return paths[:limit] if limit is not None else paths


def write_status(payload: dict[str, Any]) -> None:
    write_json(STATUS_PATH, payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze tech/mag7 option contract lifecycle with the OpenAI agent.")
    parser.add_argument("--model", default=None)
    parser.add_argument("--reasoning-effort", choices=["minimal", "low", "medium", "high"], default=None)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    if not os.environ.get("OPENAI_API_KEY") and not os.environ.get("OPENAI_ADMIN_KEY"):
        raise SystemExit("OPENAI_API_KEY or OPENAI_ADMIN_KEY is required.")

    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_handle = LOCK_PATH.open("w")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("tech/mag7 lifecycle analysis is already running")
    lock_handle.write(f"{os.getpid()}\n")
    lock_handle.flush()

    from openai import OpenAI

    agent = load_json(AGENT_PATH)
    model = args.model or os.environ.get("UOV_DERIVATIVES_AGENT_MODEL") or agent["model_default"]
    folder_model_name = safe_name(model if not args.reasoning_effort else f"{model}-{args.reasoning_effort}")
    folder = ROOT / "analysis" / f"{folder_model_name}-{today_text()}"
    records_dir = folder / "records"
    folder.mkdir(parents=True, exist_ok=True)
    records_dir.mkdir(parents=True, exist_ok=True)

    client = OpenAI()
    paths = matched_records(args.limit)
    started_at = iso_now()
    write_status(
        {
            "job": "tech_mag7_lifecycle_analysis",
            "pid": os.getpid(),
            "started_at": started_at,
            "model": model,
            "reasoning_effort": args.reasoning_effort,
            "analysis_dir": str(folder.relative_to(ROOT)),
            "total": len(paths),
            "processed": 0,
            "last_status": "starting",
        }
    )

    base_payload = {
        "requested_analysis": {
            "scope": "tech or mag7 tagged trades",
            "questions": [
                "Follow daily price action to infer when contract payoff became profitable.",
                "Did the contract ever increase in value before expiry?",
                "Did value decline or remain steady before improving?",
                "Were there profitable exit points during the trade lifetime?",
                "How many profitable exit points were there?",
                "What would have been a reasonable stop loss?",
            ],
        },
        "available_data": {
            "daily_underlying_ohlcv": True,
            "reported_entry_premium": True,
            "daily_option_contract_marks": False,
            "note": "The batch can measure intrinsic-value opportunities and payoff path, but cannot directly observe option mark-to-market without historical options data.",
        },
        "output_files": {
            "base_case": "base_case_analysis.json",
            "records": "records/<trade_key>.json",
            "post_analysis": "post_analysis.json",
            "manifest": "manifest.json",
        },
    }
    base_case = response_json(client, model, base_case_prompt(agent), base_payload, reasoning_effort=args.reasoning_effort)
    write_json(folder / "base_case_analysis.json", base_case)

    record_summaries = []
    errors = []
    for index, path in enumerate(paths, start=1):
        write_status(
            {
                "job": "tech_mag7_lifecycle_analysis",
                "pid": os.getpid(),
                "started_at": started_at,
                "updated_at": iso_now(),
                "model": model,
                "reasoning_effort": args.reasoning_effort,
                "analysis_dir": str(folder.relative_to(ROOT)),
                "total": len(paths),
                "processed": index - 1,
                "current_record": str(path.relative_to(ROOT)),
                "last_status": "running",
            }
        )
        try:
            record = load_json(path)
            metrics = lifecycle_metrics(record)
            payload = {
                "trade_record_context": compact_record_context(record),
                "deterministic_lifecycle_metrics": metrics,
                "required_answers": {
                    "contract_eventually_profitable": "Answer using close and intraday intrinsic-value opportunity metrics.",
                    "path_before_profit": "Describe whether intrinsic opportunity declined, stayed flat, or improved before first profitable opportunity.",
                    "profitable_exit_points": "Count profitable days and contiguous periods.",
                    "stop_loss": "Give a retrospective framework and explicitly state data limitations.",
                    "data_limitation": "Daily option marks are unavailable; do not claim exact option contract value path.",
                },
            }
            analysis = response_json(
                client,
                model,
                record_prompt(agent),
                payload,
                reasoning_effort=args.reasoning_effort,
            )
            artifact = {
                "generated_at": iso_now(),
                "agent": {
                    "name": agent["name"],
                    "version": agent["version"],
                    "model": model,
                    "reasoning_effort": args.reasoning_effort,
                },
                "source_record": str(path.relative_to(ROOT)),
                "deterministic_lifecycle_metrics": metrics,
                "analysis": analysis,
            }
            out_path = records_dir / f"{path.stem}.json"
            write_json(out_path, artifact)
            record_summaries.append(
                {
                    "trade_key": path.stem,
                    "ticker": metrics["ticker"],
                    "sector_tags": metrics["sector_tags"],
                    "close_profitable_day_count": metrics["profit_opportunity_metrics"]["close_profitable_day_count"],
                    "intraday_profitable_day_count": metrics["profit_opportunity_metrics"]["intraday_profitable_day_count"],
                    "complete_through_expiry": metrics["data_window"]["complete_through_expiry"],
                    "output": str(out_path.relative_to(ROOT)),
                }
            )
        except Exception as exc:
            errors.append({"record": str(path.relative_to(ROOT)), "error": str(exc)})

    post_payload = {
        "base_case_analysis": base_case,
        "batch_summary": {
            "record_count": len(paths),
            "successful_record_count": len(record_summaries),
            "error_count": len(errors),
            "records": record_summaries,
        },
        "required_output": "Summarize what was learned from the batch. Include process/research recommendations only; do not provide personalized investment advice.",
    }
    post_analysis = response_json(
        client,
        model,
        post_case_prompt(agent),
        post_payload,
        reasoning_effort=args.reasoning_effort,
    )
    write_json(folder / "post_analysis.json", post_analysis)

    manifest = {
        "generated_at": iso_now(),
        "agent": {"name": agent["name"], "version": agent["version"], "model": model, "reasoning_effort": args.reasoning_effort},
        "analysis_dir": str(folder.relative_to(ROOT)),
        "scope": {"sector_tags_any": ["tech", "mag7"], "record_count": len(paths)},
        "files": {
            "base_case_analysis": str((folder / "base_case_analysis.json").relative_to(ROOT)),
            "records_dir": str(records_dir.relative_to(ROOT)),
            "post_analysis": str((folder / "post_analysis.json").relative_to(ROOT)),
        },
        "record_summaries": record_summaries,
        "errors": errors,
    }
    write_json(folder / "manifest.json", manifest)
    write_status(
        {
            "job": "tech_mag7_lifecycle_analysis",
            "pid": os.getpid(),
            "started_at": started_at,
            "finished_at": iso_now(),
            "model": model,
            "reasoning_effort": args.reasoning_effort,
            "analysis_dir": str(folder.relative_to(ROOT)),
            "total": len(paths),
            "processed": len(paths),
            "errors": errors,
            "last_status": "finished" if not errors else "finished_with_errors",
        }
    )
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
