from __future__ import annotations

import json
import re
import subprocess
import tempfile
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from .charts import generate_pre_trade_charts
from .config import UovConfig
from .jsonio import read_json, rel, write_json
from .migration import candidate_identity, iso_from_legacy_key, quarantine
from .migration import rebuild_quarantine_review_manifest
from .schema import iso_now, normalize_record_identity, validate_trade_record
from .store import TradeStore


NEEDS_ANALYSIS_STATUSES = {
    "has_legacy_analysis_only",
    "has_transcript_only",
    "has_consolidated_transcript_only",
}


def release_date_from_variants(variants: list[str]) -> str | None:
    for value in variants:
        match = re.match(r"^(\d{2})-(\d{2})-(\d{2,4})$", value)
        if not match:
            continue
        day, month, year = match.groups()
        full_year = int(year) + 2000 if len(year) == 2 else int(year)
        return f"{full_year:04d}-{int(month):02d}-{int(day):02d}"
    return None


def canonical_from_pretrade(
    legacy_key: str,
    pre: dict[str, Any],
    coverage_item: dict[str, Any],
    config: UovConfig,
) -> dict[str, Any]:
    ticker = str(pre["ticker"]).upper()
    primary_trade_date = str(pre["trade_datetime"]).split("T")[0]
    match = coverage_item.get("match") or {}
    canonical = {
        "trade_key": "",
        "uuid": "",
        "ticker": ticker,
        "underlying": pre.get("underlying"),
        "primary_trade_date": primary_trade_date,
        "video_release_date": release_date_from_variants(coverage_item.get("video_release_date_variants_from_filename") or [])
        or iso_from_legacy_key(legacy_key)[1]
        or primary_trade_date,
        "source_video": {
            "youtube_video_id": legacy_key,
            "youtube_url": None,
            "channel_id": None,
            "channel_name": None,
            "video_title": coverage_item.get("video_title_from_filename"),
            "legacy_key": legacy_key,
            "legacy_key_date": iso_from_legacy_key(legacy_key)[1],
            "representative_video_path": coverage_item.get("representative_video_path"),
            "all_video_paths": coverage_item.get("all_video_paths") or [],
        },
        "ingest": {
            "ingested_at": iso_now(),
            "transcript_path": match.get("transcript_path"),
            "frames_dir": str(Path(match["transcript_path"]).parent / "frames") if match.get("transcript_path") else None,
            "manifest_path": None,
            "analysis_path": match.get("analysis_path"),
            "consolidated_paths": match.get("consolidated_paths"),
        },
        "trades": pre.get("trades") or [],
        "pre_trade_analysis": {
            "summary": (pre.get("analysis") or {}).get("summary"),
            "trade_type": (pre.get("analysis") or {}).get("trade_type") or ["unknown"],
            "directional_prediction": None,
            "prior_position_context": None,
            "confidence": (pre.get("analysis") or {}).get("confidence"),
            "charts": {},
            "evidence": pre.get("evidence") or [],
        },
        "analysis_metadata": {
            "provider": "legacy_transcript_heuristic",
            "model": None,
            "prompt_version": "legacy-heuristic-v1",
            "created_at": iso_now(),
        },
    }
    return normalize_record_identity(canonical)


def date_after_release(record: dict[str, Any]) -> bool:
    try:
        primary = date.fromisoformat(record["primary_trade_date"])
        release = date.fromisoformat(record["video_release_date"])
    except Exception:
        return False
    return primary > release


def analyze_transcripts(entries: dict[str, list[dict[str, Any]]], config: UovConfig) -> dict[str, dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="uoa-backfill-") as tmp:
        path = Path(tmp) / "consolidated.json"
        write_json(path, entries)
        subprocess.run(
            ["node", str(config.root / "analyze_consolidated_transcripts.mjs"), str(path)],
            cwd=config.root,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        analyzed = read_json(path)
    return analyzed


def pretrade_from_coverage_item(item: dict[str, Any], config: UovConfig) -> tuple[str, dict[str, Any]]:
    match = item.get("match") or {}
    legacy_key = match.get("folder") or match.get("consolidated_key")
    if not legacy_key:
        raise ValueError("coverage item has no legacy key")

    if item["status"] == "has_legacy_analysis_only":
        return legacy_key, read_json(config.root / match["analysis_path"])

    if item["status"] == "has_transcript_only":
        transcript = read_json(config.root / match["transcript_path"])
        return legacy_key, analyze_transcripts({legacy_key: transcript}, config)[legacy_key]

    if item["status"] == "has_consolidated_transcript_only":
        paths = match.get("consolidated_paths") or []
        if not paths:
            raise ValueError(f"{legacy_key}: no consolidated_paths")
        consolidated = read_json(config.root / paths[0])
        transcript = consolidated[legacy_key]
        return legacy_key, analyze_transcripts({legacy_key: transcript}, config)[legacy_key]

    raise ValueError(f"unsupported status: {item['status']}")


def process_coverage_needs_analysis(
    coverage_path: Path | None = None,
    *,
    config: UovConfig | None = None,
    generate_charts: bool = False,
    limit: int | None = None,
) -> dict[str, Any]:
    config = config or UovConfig.load()
    coverage_path = coverage_path or (config.root / "results" / "video_analysis_coverage.json")
    coverage_path = coverage_path if coverage_path.is_absolute() else config.root / coverage_path
    coverage = read_json(coverage_path)
    items = [item for item in coverage.get("needs_analysis", []) if item.get("status") in NEEDS_ANALYSIS_STATUSES]
    if limit is not None:
        items = items[:limit]

    store = TradeStore(config)
    candidates: dict[str, list[tuple[dict[str, Any], str]]] = defaultdict(list)
    review_items = []
    processed = []

    for item in items:
        try:
            legacy_key, pre = pretrade_from_coverage_item(item, config)
            ticker, trade_date, evidence, category = candidate_identity(legacy_key, {"pre-trade": pre})
            if category != "clean":
                target = quarantine(
                    config,
                    category,
                    legacy_key,
                    {
                        "legacy_key": legacy_key,
                        "coverage_status": item.get("status"),
                        "evidence": evidence,
                        "pre_trade": pre,
                        "coverage_item": item,
                    },
                )
                review_items.append({"legacy_key": legacy_key, "reason": category, "quarantine_path": rel(target, config.root)})
                continue
            record = canonical_from_pretrade(legacy_key, pre, item, config)
            if date_after_release(record):
                target = quarantine(
                    config,
                    "low_confidence",
                    legacy_key,
                    {
                        "legacy_key": legacy_key,
                        "reason": "primary_trade_date is after video_release_date; heuristic may have selected expiration date",
                        "record": record,
                        "coverage_item": item,
                    },
                )
                review_items.append(
                    {
                        "legacy_key": legacy_key,
                        "reason": "trade_date_after_video_release",
                        "quarantine_path": rel(target, config.root),
                    }
                )
                continue
            errors = validate_trade_record(record)
            if errors:
                target = quarantine(
                    config,
                    "low_confidence",
                    legacy_key,
                    {"legacy_key": legacy_key, "errors": errors, "record": record, "coverage_item": item},
                )
                review_items.append({"legacy_key": legacy_key, "reason": "validation_failed", "quarantine_path": rel(target, config.root)})
                continue
            candidates[record["trade_key"]].append((record, legacy_key))
        except Exception as error:
            legacy_key = (item.get("match") or {}).get("folder") or (item.get("match") or {}).get("consolidated_key") or item["group_key"]
            target = quarantine(config, "low_confidence", legacy_key, {"error": str(error), "coverage_item": item})
            review_items.append({"legacy_key": legacy_key, "reason": "processing_error", "quarantine_path": rel(target, config.root)})

    for trade_key, rows in sorted(candidates.items()):
        existing_path = store.record_path(trade_key)
        if existing_path.exists():
            target = quarantine(
                config,
                "duplicate_canonical_identity",
                trade_key,
                {
                    "trade_key": trade_key,
                    "reason": "backfill resolved to an existing canonical trade key",
                    "existing_record_path": rel(existing_path, config.root),
                    "candidates": [{"legacy_key": legacy_key, "record": record} for record, legacy_key in rows],
                },
            )
            for _record, legacy_key in rows:
                review_items.append(
                    {
                        "legacy_key": legacy_key,
                        "trade_key": trade_key,
                        "reason": "duplicate_canonical_identity",
                        "quarantine_path": rel(target, config.root),
                    }
                )
            continue
        if len(rows) > 1:
            target = quarantine(
                config,
                "duplicate_canonical_identity",
                trade_key,
                {
                    "trade_key": trade_key,
                    "reason": "multiple backfill records resolved to the same canonical trade key",
                    "candidates": [{"legacy_key": legacy_key, "record": record} for record, legacy_key in rows],
                },
            )
            for _record, legacy_key in rows:
                review_items.append(
                    {
                        "legacy_key": legacy_key,
                        "trade_key": trade_key,
                        "reason": "duplicate_canonical_identity",
                        "quarantine_path": rel(target, config.root),
                    }
                )
            continue
        record, legacy_key = rows[0]
        if generate_charts:
            generate_pre_trade_charts(record, config)
        store.save(record)
        processed.append({"legacy_key": legacy_key, "trade_key": trade_key, "record_path": rel(store.record_path(trade_key), config.root)})

    manifest = {
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "coverage_path": rel(coverage_path, config.root),
        "input_items": len(items),
        "processed_count": len(processed),
        "review_required": len(review_items),
        "processed": processed,
        "review_items": review_items,
    }
    write_json(config.root / "results" / "backfill_manifest.json", manifest)
    rebuild_quarantine_review_manifest(config)
    return manifest
