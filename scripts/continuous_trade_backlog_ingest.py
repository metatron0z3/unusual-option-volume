from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from uov_mcp.config import UovConfig
from uov_mcp.ingest import ingest_youtube_url
from uov_mcp.jsonio import read_json, write_json


TRADE_BACKLOG_STATUSES = {"needs_ingest", "older_uningested_public_trade"}


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json_or_empty(path: Path) -> Any:
    if not path.exists():
        return {}
    return read_json(path)


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def manifest_video_ids(config: UovConfig) -> set[str]:
    ids: set[str] = set()
    for path in config.path("paths", "ingest_dir").glob("*/run_manifest.json"):
        try:
            manifest = read_json(path)
        except Exception:
            continue
        video_id = manifest.get("youtube_video_id") or manifest.get("run_id")
        if video_id:
            ids.add(str(video_id))
    return ids


def existing_record_video_ids(config: UovConfig) -> set[str]:
    ids: set[str] = set()
    for path in config.path("paths", "records_dir").glob("*.json"):
        try:
            record = read_json(path)
        except Exception:
            continue
        source = record.get("source_video") or {}
        if source.get("youtube_video_id"):
            ids.add(str(source["youtube_video_id"]))
        for related in record.get("related_source_videos") or []:
            if related.get("youtube_video_id"):
                ids.add(str(related["youtube_video_id"]))
    return ids


def successful_batch_video_ids(config: UovConfig) -> set[str]:
    ids: set[str] = set()
    for path in (config.root / "results").glob("*.json"):
        try:
            payload = read_json(path)
        except Exception:
            continue
        if isinstance(payload, dict):
            for video_id in payload.get("processed_video_ids") or []:
                ids.add(str(video_id))
            for item in payload.get("results") or []:
                if not isinstance(item, dict):
                    continue
                video_id = item.get("youtube_video_id")
                if not video_id:
                    continue
                if item.get("status") == "ok" or item.get("executed") is True or item.get("manifests"):
                    ids.add(str(video_id))
    return ids


def processed_video_ids(config: UovConfig) -> set[str]:
    return manifest_video_ids(config) | existing_record_video_ids(config) | successful_batch_video_ids(config)


def failed_attempt_counts(config: UovConfig) -> Counter[str]:
    attempts: Counter[str] = Counter()
    for path in (config.root / "results").glob("continuous_trade_backlog_ingest_batch_*.json"):
        try:
            payload = read_json(path)
        except Exception:
            continue
        for item in payload.get("results") or []:
            if not isinstance(item, dict):
                continue
            video_id = item.get("youtube_video_id")
            if video_id and item.get("status") == "error":
                attempts[str(video_id)] += 1
    return attempts


def dedupe_inventory(config: UovConfig, processed_ids: set[str], failed_counts: Counter[str], max_attempts: int) -> dict[str, Any]:
    inventory_path = config.root / "results" / "channel_inventory.json"
    inventory = load_json_or_empty(inventory_path)
    entries = inventory.get("entries") or []
    seen: set[str] = set()
    deduped = []
    duplicate_count = 0
    adjusted_processed_count = 0

    status_rank = {
        "already_ingested_and_analyzed": 0,
        "already_ingested_needs_review": 1,
        "needs_ingest": 2,
        "older_uningested_public_trade": 3,
        "not_trade_related": 4,
    }
    sorted_entries = sorted(
        entries,
        key=lambda entry: (
            str(entry.get("youtube_video_id") or ""),
            status_rank.get(str(entry.get("ingest_status")), 99),
            str(entry.get("published_at") or "9999-12-31"),
        ),
    )
    for entry in sorted_entries:
        video_id = str(entry.get("youtube_video_id") or "")
        if not video_id:
            continue
        if video_id in seen:
            duplicate_count += 1
            continue
        seen.add(video_id)
        item = dict(entry)
        if item.get("ingest_status") in TRADE_BACKLOG_STATUSES and video_id in processed_ids:
            item["previous_ingest_status"] = item["ingest_status"]
            item["ingest_status"] = "already_ingested_pending_analysis"
            item["reason"] = "matched local ingest manifest or prior successful batch by YouTube ID"
            adjusted_processed_count += 1
        elif item.get("ingest_status") in TRADE_BACKLOG_STATUSES and failed_counts[video_id] >= max_attempts:
            item["previous_ingest_status"] = item["ingest_status"]
            item["ingest_status"] = "ingest_error_max_attempts"
            item["ingest_attempts"] = failed_counts[video_id]
            item["reason"] = f"skipped after {failed_counts[video_id]} failed ingest attempts"
        deduped.append(item)

    status_counts = Counter(str(entry.get("ingest_status")) for entry in deduped)
    payload = {
        "generated_at": iso_now(),
        "source_inventory_path": "results/channel_inventory.json",
        "video_count": len(deduped),
        "duplicate_video_id_count": duplicate_count,
        "processed_id_count": len(processed_ids),
        "adjusted_processed_trade_backlog_count": adjusted_processed_count,
        "status_counts": dict(sorted(status_counts.items())),
        "entries": deduped,
    }
    write_json(config.root / "results" / "channel_inventory_deduped.json", payload)
    return payload


def remaining_queue(deduped_inventory: dict[str, Any]) -> list[dict[str, Any]]:
    queue = [
        entry
        for entry in deduped_inventory.get("entries", [])
        if entry.get("ingest_status") in TRADE_BACKLOG_STATUSES
    ]
    status_rank = {"older_uningested_public_trade": 0, "needs_ingest": 1}
    queue.sort(
        key=lambda entry: (
            status_rank.get(str(entry.get("ingest_status")), 99),
            str(entry.get("published_at") or "9999-12-31"),
            str(entry.get("youtube_video_id") or ""),
        )
    )
    return queue


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")


def write_status(path: Path, payload: dict[str, Any]) -> None:
    write_json(path, payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Continuously ingest deduped trade-related channel backlog.")
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--heartbeat-seconds", type=int, default=900)
    parser.add_argument("--sleep-between-batches", type=int, default=5)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--max-batches", type=int, default=None)
    args = parser.parse_args()

    config = UovConfig.load()
    status_path = config.root / "results" / "job_status" / "continuous_trade_backlog_ingest.json"
    log_path = config.root / "output" / "process_logs" / "continuous_trade_backlog_ingest.jsonl"
    lock_path = config.root / "results" / "job_status" / "continuous_trade_backlog_ingest.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_handle = lock_path.open("w")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        append_jsonl(log_path, {"event": "lock_busy", "at": iso_now(), "pid": os.getpid(), "lock_path": rel(lock_path, config.root)})
        return 0
    lock_handle.write(f"{os.getpid()}\n")
    lock_handle.flush()
    stop_requested = False

    def request_stop(_signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    started_at = iso_now()
    batch_index = 0
    totals = Counter()
    last_heartbeat = 0.0

    append_jsonl(log_path, {"event": "started", "at": started_at, "pid": os.getpid(), "batch_size": args.batch_size})

    while not stop_requested:
        processed_ids = processed_video_ids(config)
        failed_counts = failed_attempt_counts(config)
        deduped = dedupe_inventory(config, processed_ids, failed_counts, args.max_attempts)
        queue = remaining_queue(deduped)
        remaining = len(queue)
        status_counts = deduped.get("status_counts") or {}
        now = time.monotonic()
        status = {
            "job": "continuous_trade_backlog_ingest",
            "pid": os.getpid(),
            "started_at": started_at,
            "updated_at": iso_now(),
            "batch_size": args.batch_size,
            "batches_completed": batch_index,
            "totals": dict(totals),
            "remaining_trade_related_to_ingest": remaining,
            "deduped_inventory_path": "results/channel_inventory_deduped.json",
            "status_counts": status_counts,
            "last_status": "running",
            "log_path": rel(log_path, config.root),
        }
        write_status(status_path, status)
        if now - last_heartbeat >= args.heartbeat_seconds:
            append_jsonl(log_path, {"event": "heartbeat", **status})
            last_heartbeat = now
        if remaining == 0:
            status["last_status"] = "finished"
            status["finished_at"] = iso_now()
            write_status(status_path, status)
            append_jsonl(log_path, {"event": "finished", **status})
            return 0
        if args.max_batches is not None and batch_index >= args.max_batches:
            status["last_status"] = "max_batches_reached"
            write_status(status_path, status)
            append_jsonl(log_path, {"event": "max_batches_reached", **status})
            return 0

        batch_index += 1
        batch = queue[: args.batch_size]
        batch_results = []
        batch_started_at = iso_now()
        append_jsonl(
            log_path,
            {
                "event": "batch_started",
                "at": batch_started_at,
                "batch_index": batch_index,
                "batch_size": len(batch),
                "remaining_before_batch": remaining,
            },
        )
        for item_index, item in enumerate(batch, start=1):
            video_id = str(item["youtube_video_id"])
            item_status = {
                "job": "continuous_trade_backlog_ingest",
                "pid": os.getpid(),
                "started_at": started_at,
                "updated_at": iso_now(),
                "batch_size": args.batch_size,
                "batches_completed": batch_index - 1,
                "current_batch": batch_index,
                "current_batch_item": item_index,
                "current_video_id": video_id,
                "current_title": item.get("title"),
                "remaining_trade_related_to_ingest": remaining,
                "totals": dict(totals),
                "last_status": "ingesting",
                "deduped_inventory_path": "results/channel_inventory_deduped.json",
                "log_path": rel(log_path, config.root),
            }
            write_status(status_path, item_status)
            try:
                manifests = ingest_youtube_url(item["youtube_url"], config=config)
                manifest_paths = [manifest["artifacts"]["manifest_path"] for manifest in manifests]
                result = {
                    "youtube_video_id": video_id,
                    "youtube_url": item["youtube_url"],
                    "title": item.get("title"),
                    "status": "ok",
                    "manifests": manifest_paths,
                }
                totals["ok"] += 1
            except Exception as exc:
                result = {
                    "youtube_video_id": video_id,
                    "youtube_url": item["youtube_url"],
                    "title": item.get("title"),
                    "status": "error",
                    "error": str(exc),
                }
                totals["error"] += 1
            batch_results.append(result)
            append_jsonl(log_path, {"event": "item_finished", "at": iso_now(), "batch_index": batch_index, **result})

        batch_manifest = {
            "batch": f"continuous_trade_backlog_ingest_{batch_index:04d}",
            "generated_at": iso_now(),
            "batch_index": batch_index,
            "count": len(batch_results),
            "results": batch_results,
        }
        batch_path = config.root / "results" / f"continuous_trade_backlog_ingest_batch_{batch_index:04d}.json"
        write_json(batch_path, batch_manifest)
        append_jsonl(
            log_path,
            {
                "event": "batch_finished",
                "at": batch_manifest["generated_at"],
                "batch_index": batch_index,
                "output": rel(batch_path, config.root),
                "ok": sum(1 for item in batch_results if item["status"] == "ok"),
                "error": sum(1 for item in batch_results if item["status"] == "error"),
            },
        )
        time.sleep(args.sleep_between_batches)

    stopped = {
        "job": "continuous_trade_backlog_ingest",
        "pid": os.getpid(),
        "started_at": started_at,
        "updated_at": iso_now(),
        "last_status": "stopped",
        "batches_completed": batch_index,
        "totals": dict(totals),
        "log_path": rel(log_path, config.root),
    }
    write_status(status_path, stopped)
    append_jsonl(log_path, {"event": "stopped", **stopped})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
