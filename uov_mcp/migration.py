from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from collections import defaultdict

from .charts import generate_pre_trade_charts
from .config import UovConfig
from .jsonio import read_json, rel, write_json
from .schema import iso_now, normalize_record_identity, validate_trade_record
from .store import TradeStore


LEGACY_KEY_RE = re.compile(r"^([A-Z][A-Z0-9]{0,5})-(\d{2})-(\d{2})-(\d{2,4})$")


def iso_from_legacy_key(key: str) -> tuple[str | None, str | None]:
    match = LEGACY_KEY_RE.match(key)
    if not match:
        return None, None
    ticker, day, month, year = match.groups()
    full_year = int(year) + 2000 if len(year) == 2 else int(year)
    return ticker, f"{full_year:04d}-{int(month):02d}-{int(day):02d}"


def date_from_trade_datetime(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return str(value).split("T")[0]
    except Exception:
        return None


def candidate_identity(legacy_key: str, record: dict[str, Any]) -> tuple[str | None, str | None, list[str], str]:
    reasons: list[str] = []
    pre = record.get("pre-trade") or record.get("pre_trade") or {}
    ticker_values = set()
    trade_datetime_date = None
    legacy_key_date = None
    if pre.get("ticker"):
        ticker_values.add(str(pre["ticker"]).upper())
        reasons.append("ticker from pre-trade.ticker")
    key_ticker, key_date = iso_from_legacy_key(legacy_key)
    if key_ticker:
        ticker_values.add(key_ticker)
        reasons.append("ticker from legacy key")
    if key_date:
        legacy_key_date = key_date
        reasons.append("legacy key date preserved as non-canonical metadata")
    for source in (pre.get("trade_datetime"), record.get("primary_trade_date")):
        parsed = date_from_trade_datetime(source)
        if parsed:
            trade_datetime_date = parsed
            reasons.append("date from trade datetime")
            break
    if len(ticker_values) > 1:
        return None, None, reasons, "conflicting_identity"
    ticker = next(iter(ticker_values), None)
    trade_date = trade_datetime_date or legacy_key_date
    if not ticker:
        return None, trade_date, reasons, "missing_ticker"
    if not trade_date:
        return ticker, None, reasons, "missing_trade_date"
    confidence = "high" if trade_datetime_date and (not key_ticker or key_ticker == ticker) else "medium"
    return ticker, trade_date, reasons, "clean" if confidence == "high" else "low_confidence"


def canonical_from_legacy(legacy_key: str, record: dict[str, Any], ticker: str, trade_date: str, source_file: Path) -> dict[str, Any]:
    pre = record.get("pre-trade") or record.get("pre_trade") or {}
    source_video = record.get("source_video") or {}
    canonical = {
        "trade_key": "",
        "uuid": "",
        "ticker": ticker,
        "underlying": pre.get("underlying"),
        "primary_trade_date": trade_date,
        "video_release_date": record.get("video_release_date") or trade_date,
        "source_video": {
            "youtube_video_id": source_video.get("youtube_video_id") or pre.get("source_folder") or legacy_key,
            "youtube_url": source_video.get("youtube_url"),
            "channel_id": source_video.get("channel_id"),
            "channel_name": source_video.get("channel_name"),
            "video_title": source_video.get("video_title"),
            "legacy_key": legacy_key,
            "legacy_key_date": iso_from_legacy_key(legacy_key)[1],
            "legacy_source_file": str(source_file),
        },
        "ingest": {
            "ingested_at": record.get("ingested_at") or iso_now(),
            "transcript_path": record.get("transcript_path"),
            "frames_dir": record.get("frames_dir"),
            "manifest_path": record.get("manifest_path"),
        },
        "trades": pre.get("trades") or record.get("trades") or [],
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
            "provider": "legacy_migration",
            "model": None,
            "prompt_version": "legacy-migration-v1",
            "created_at": iso_now(),
        },
    }
    return normalize_record_identity(canonical)


def quarantine(config: UovConfig, category: str, name: str, payload: dict[str, Any]) -> Path:
    path = config.path("paths", "quarantine_dir") / category / f"{re.sub(r'[^A-Za-z0-9_.-]+', '-', name)}.json"
    return write_json(path, payload)


def migrate_existing_records(input_path: Path | None = None, *, config: UovConfig | None = None, generate_charts: bool = True) -> dict[str, Any]:
    config = config or UovConfig.load()
    source = input_path or (config.root / "results" / "analyzed-combined.json")
    source = source if source.is_absolute() else config.root / source
    payload = read_json(source)
    store = TradeStore(config)
    review_items = []
    clean = []
    if not isinstance(payload, dict):
        raise ValueError("legacy input must be a JSON object")
    clean_candidates = defaultdict(list)

    for legacy_key, legacy_record in payload.items():
        if not isinstance(legacy_record, dict):
            target = quarantine(config, "low_confidence", legacy_key, {"legacy_key": legacy_key, "record": legacy_record})
            review_items.append({"legacy_key": legacy_key, "reason": "record is not an object", "quarantine_path": rel(target, config.root)})
            continue
        ticker, trade_date, evidence, category = candidate_identity(legacy_key, legacy_record)
        if category != "clean":
            target = quarantine(
                config,
                category,
                legacy_key,
                {"legacy_key": legacy_key, "source_file": rel(source, config.root), "evidence": evidence, "record": legacy_record},
            )
            review_items.append({"legacy_key": legacy_key, "reason": category, "quarantine_path": rel(target, config.root)})
            continue
        record = canonical_from_legacy(legacy_key, legacy_record, ticker or "", trade_date or "", source)
        errors = validate_trade_record(record)
        if errors:
            target = quarantine(config, "low_confidence", legacy_key, {"legacy_key": legacy_key, "errors": errors, "record": record})
            review_items.append({"legacy_key": legacy_key, "reason": "validation_failed", "quarantine_path": rel(target, config.root)})
            continue
        clean_candidates[record["trade_key"]].append((legacy_key, record))

    for trade_key, candidates in sorted(clean_candidates.items()):
        if len(candidates) > 1:
            target = quarantine(
                config,
                "duplicate_canonical_identity",
                trade_key,
                {
                    "trade_key": trade_key,
                    "reason": "multiple legacy records resolved to the same canonical trade key",
                    "candidates": [
                        {
                            "legacy_key": legacy_key,
                            "uuid": record["uuid"],
                            "source_video": record.get("source_video"),
                            "pre_trade_analysis": record.get("pre_trade_analysis"),
                            "trades": record.get("trades"),
                        }
                        for legacy_key, record in candidates
                    ],
                },
            )
            for legacy_key, _record in candidates:
                review_items.append(
                    {
                        "legacy_key": legacy_key,
                        "trade_key": trade_key,
                        "reason": "duplicate_canonical_identity",
                        "quarantine_path": rel(target, config.root),
                    }
                )
            continue
        _legacy_key, record = candidates[0]
        if generate_charts:
            generate_pre_trade_charts(record, config)
        store.save(record)
        clean.append(record["trade_key"])
    manifest = {
        "generated_at": iso_now(),
        "source_file": rel(source, config.root),
        "clean_records": len(clean),
        "clean_trade_keys": clean,
        "review_required": len(review_items),
        "items": review_items,
    }
    manifest_path = config.path("paths", "quarantine_dir") / "review_manifest.json"
    write_json(manifest_path, manifest)
    return manifest


def list_quarantined_records(config: UovConfig | None = None) -> dict[str, Any]:
    config = config or UovConfig.load()
    manifest = config.path("paths", "quarantine_dir") / "review_manifest.json"
    return read_json(manifest) if manifest.exists() else {"items": []}


def rebuild_quarantine_review_manifest(config: UovConfig | None = None) -> dict[str, Any]:
    config = config or UovConfig.load()
    quarantine_dir = config.path("paths", "quarantine_dir")
    items = []
    for path in sorted(quarantine_dir.glob("**/*.json")):
        if path.name == "review_manifest.json":
            continue
        try:
            payload = read_json(path)
        except Exception as error:
            items.append(
                {
                    "legacy_key": path.stem,
                    "reason": "unreadable_quarantine_file",
                    "error": str(error),
                    "quarantine_path": rel(path, config.root),
                }
            )
            continue
        reason = payload.get("reason") or path.parent.name
        if payload.get("legacy_key"):
            items.append(
                {
                    "legacy_key": payload.get("legacy_key"),
                    "reason": reason,
                    "quarantine_path": rel(path, config.root),
                }
            )
        for candidate in payload.get("candidates", []) or []:
            if candidate.get("legacy_key"):
                items.append(
                    {
                        "legacy_key": candidate.get("legacy_key"),
                        "trade_key": payload.get("trade_key"),
                        "reason": reason,
                        "quarantine_path": rel(path, config.root),
                    }
                )
    deduped = []
    seen = set()
    for item in items:
        key = (item.get("legacy_key"), item.get("trade_key"), item.get("quarantine_path"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    manifest = {
        "generated_at": iso_now(),
        "review_required": len(deduped),
        "items": deduped,
    }
    write_json(quarantine_dir / "review_manifest.json", manifest)
    return manifest
