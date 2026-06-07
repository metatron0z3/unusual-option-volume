from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


TOP_LEVEL_ORDER = [
    "ticker",
    "sector",
    "trade_key",
    "trades",
    "primary_trade_date",
    "pre_trade_analysis",
    "underlying",
    "uuid",
    "video_release_date",
    "post_trade",
]

METADATA_ORDER = [
    "source_video",
    "related_source_videos",
    "ingest",
    "analysis_metadata",
    "price_action_snapshots",
    "snapshot_limitations",
]


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def ordered_record(record: dict[str, Any]) -> dict[str, Any]:
    ordered: dict[str, Any] = {}
    for key in TOP_LEVEL_ORDER:
        if key in record:
            ordered[key] = record[key]
    for key in METADATA_ORDER:
        if key in record and key not in ordered:
            ordered[key] = record[key]
    for key, value in record.items():
        if key not in ordered:
            ordered[key] = value
    return ordered


def main() -> int:
    parser = argparse.ArgumentParser(description="Reorder canonical trade record JSON keys for easier inspection.")
    parser.add_argument("--records-dir", default="results/trades")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    records_dir = Path(args.records_dir)
    if not records_dir.is_absolute():
        records_dir = ROOT / records_dir

    status_path = ROOT / "results" / "job_status" / "reorder_trade_records.json"
    status_path.parent.mkdir(parents=True, exist_ok=True)
    records = sorted(records_dir.glob("*.json"))
    changed = []
    errors = []
    started_at = iso_now()

    status_path.write_text(
        json.dumps(
            {
                "job": "reorder_trade_records",
                "started_at": started_at,
                "records_dir": str(records_dir.relative_to(ROOT)),
                "record_count": len(records),
                "processed": 0,
                "changed": 0,
                "errors": [],
                "last_status": "running",
                "dry_run": args.dry_run,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )

    for index, path in enumerate(records, start=1):
        try:
            original_text = path.read_text()
            record = json.loads(original_text)
            if not isinstance(record, dict):
                raise ValueError("record JSON root is not an object")
            reordered = ordered_record(record)
            new_text = json.dumps(reordered, indent=2, ensure_ascii=False) + "\n"
            if new_text != original_text:
                changed.append(str(path.relative_to(ROOT)))
                if not args.dry_run:
                    tmp_path = path.with_suffix(path.suffix + ".tmp")
                    tmp_path.write_text(new_text)
                    tmp_path.replace(path)
        except Exception as exc:
            errors.append({"path": str(path.relative_to(ROOT)), "error": str(exc)})

        status_path.write_text(
            json.dumps(
                {
                    "job": "reorder_trade_records",
                    "started_at": started_at,
                    "updated_at": iso_now(),
                    "records_dir": str(records_dir.relative_to(ROOT)),
                    "record_count": len(records),
                    "processed": index,
                    "changed": len(changed),
                    "errors": errors,
                    "last_record": str(path.relative_to(ROOT)),
                    "last_status": "running",
                    "dry_run": args.dry_run,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )

    result = {
        "job": "reorder_trade_records",
        "started_at": started_at,
        "finished_at": iso_now(),
        "records_dir": str(records_dir.relative_to(ROOT)),
        "record_count": len(records),
        "processed": len(records),
        "changed": len(changed),
        "errors": errors,
        "last_status": "finished" if not errors else "finished_with_errors",
        "dry_run": args.dry_run,
    }
    status_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
