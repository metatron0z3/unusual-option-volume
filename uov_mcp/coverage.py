from __future__ import annotations

import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import UovConfig
from .jsonio import write_json


def normalized_video_title(path: str) -> str:
    stem = Path(path).stem
    stem = re.sub(r"-\d{2}-\d{2}-\d{2,4}$", "", stem)
    return re.sub(r"[^a-z0-9]+", "", stem.lower())


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_mapping(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Video mapping not found: {path}")
    payload = json.loads(path.read_text())
    if not isinstance(payload.get("records"), list):
        raise ValueError(f"Video mapping has no records list: {path}")
    return payload


def primary_match(record: dict[str, Any]) -> dict[str, Any]:
    matches = record.get("matches") or []
    return matches[0] if matches else {}


def legacy_key_from_match(match: dict[str, Any]) -> str | None:
    return match.get("folder") or match.get("consolidated_key")


def current_record_indexes(config: UovConfig) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    canonical: dict[str, list[str]] = {}
    trades_dir = config.root / "results" / "trades"
    for path in trades_dir.glob("*.json"):
        try:
            payload = json.loads(path.read_text())
        except Exception:
            continue
        legacy_key = (payload.get("source_video") or {}).get("legacy_key")
        if legacy_key:
            canonical.setdefault(legacy_key, []).append(str(path.relative_to(config.root)))

    quarantine: dict[str, list[str]] = {}
    review_manifest = config.root / "results" / "quarantine" / "review_manifest.json"
    if review_manifest.exists():
        try:
            payload = json.loads(review_manifest.read_text())
        except Exception:
            payload = {}
        for item in payload.get("items", []):
            legacy_key = item.get("legacy_key")
            path = item.get("quarantine_path")
            if legacy_key and path:
                quarantine.setdefault(legacy_key, []).append(path)
    quarantine_dir = config.root / "results" / "quarantine"
    for path in quarantine_dir.glob("**/*.json"):
        if path.name == "review_manifest.json":
            continue
        try:
            payload = json.loads(path.read_text())
        except Exception:
            continue
        rel_path = str(path.relative_to(config.root))
        legacy_key = payload.get("legacy_key")
        if legacy_key:
            quarantine.setdefault(legacy_key, [])
            if rel_path not in quarantine[legacy_key]:
                quarantine[legacy_key].append(rel_path)
        for candidate in payload.get("candidates", []) or []:
            legacy_key = candidate.get("legacy_key")
            if legacy_key:
                quarantine.setdefault(legacy_key, [])
                if rel_path not in quarantine[legacy_key]:
                    quarantine[legacy_key].append(rel_path)
    return canonical, quarantine


def refresh_match_links(record: dict[str, Any], canonical: dict[str, list[str]], quarantine: dict[str, list[str]]) -> None:
    for match in record.get("matches") or []:
        legacy_key = legacy_key_from_match(match)
        if not legacy_key:
            continue
        match["canonical_record_paths"] = canonical.get(legacy_key, [])
        match["quarantine_paths"] = quarantine.get(legacy_key, [])


def record_status(record: dict[str, Any]) -> str:
    match = primary_match(record)
    if match.get("canonical_record_paths"):
        return "canonical_record_exists"
    if match.get("quarantine_paths"):
        return "quarantined_needs_review"
    if match.get("analysis_path"):
        return "has_legacy_analysis_only"
    if match.get("transcript_path"):
        return "has_transcript_only"
    if match.get("consolidated_paths"):
        return "has_consolidated_transcript_only"
    return "raw_video_only"


STATUS_PRIORITY = {
    "canonical_record_exists": 0,
    "quarantined_needs_review": 1,
    "has_legacy_analysis_only": 2,
    "has_transcript_only": 3,
    "has_consolidated_transcript_only": 4,
    "raw_video_only": 5,
}


def best_record(records: list[dict[str, Any]]) -> dict[str, Any]:
    return sorted(records, key=lambda item: STATUS_PRIORITY[record_status(item)])[0]


def build_video_analysis_coverage(
    mapping_path: Path | None = None,
    output_path: Path | None = None,
    *,
    config: UovConfig | None = None,
) -> dict[str, Any]:
    config = config or UovConfig.load()
    mapping_path = mapping_path or (config.root / "results" / "video_json_mapping.json")
    output_path = output_path or (config.root / "results" / "video_analysis_coverage.json")
    mapping_path = mapping_path if mapping_path.is_absolute() else config.root / mapping_path
    output_path = output_path if output_path.is_absolute() else config.root / output_path

    mapping = load_mapping(mapping_path)
    canonical, quarantine = current_record_indexes(config)
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in mapping["records"]:
        refresh_match_links(record, canonical, quarantine)
        groups.setdefault(normalized_video_title(record["video_path"]), []).append(record)

    unique_videos = []
    duplicate_groups = []
    for group_key, records in sorted(groups.items()):
        chosen = best_record(records)
        status = record_status(chosen)
        match = primary_match(chosen)
        entry = {
            "group_key": group_key,
            "status": status,
            "representative_video_path": chosen["video_path"],
            "video_title_from_filename": chosen.get("video_title_from_filename"),
            "video_release_date_variants_from_filename": chosen.get("video_release_date_variants_from_filename") or [],
            "ticker_from_filename": chosen.get("ticker_from_filename"),
            "download_count": len(records),
            "all_video_paths": [record["video_path"] for record in records],
            "match": match,
        }
        unique_videos.append(entry)
        if len(records) > 1:
            duplicate_groups.append(entry)

    status_counts = Counter(video["status"] for video in unique_videos)
    needs_analysis_statuses = {
        "has_legacy_analysis_only",
        "has_transcript_only",
        "has_consolidated_transcript_only",
        "raw_video_only",
    }
    needs_analysis = [video for video in unique_videos if video["status"] in needs_analysis_statuses]
    needs_review = [video for video in unique_videos if video["status"] == "quarantined_needs_review"]

    payload = {
        "generated_at": iso_now(),
        "mapping_path": str(mapping_path.relative_to(config.root)),
        "archived_video_file_count": len(mapping["records"]),
        "unique_video_count": len(unique_videos),
        "duplicate_group_count": len(duplicate_groups),
        "status_counts": dict(status_counts),
        "canonical_count": status_counts.get("canonical_record_exists", 0),
        "quarantine_count": status_counts.get("quarantined_needs_review", 0),
        "needs_analysis_count": len(needs_analysis),
        "needs_review_count": len(needs_review),
        "needs_analysis": needs_analysis,
        "needs_review": needs_review,
        "duplicates": duplicate_groups,
        "unique_videos": unique_videos,
    }
    write_json(output_path, payload)
    return payload
