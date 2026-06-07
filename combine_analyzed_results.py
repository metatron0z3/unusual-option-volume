import json
import re
import shutil
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).parent
RESULTS_DIR = ROOT / "results"
OUTPUT_PATH = RESULTS_DIR / "analyzed-combined.json"
DUPLICATES_DIR = RESULTS_DIR / "duplicates"
UNREADABLE_DIR = DUPLICATES_DIR / "unreadable"


def safe_name(value):
    return re.sub(r"[/\x00]+", "_", str(value)).strip() or "unnamed"


def analyzed_sort_key(path):
    suffix = path.stem.removeprefix("analyzed-")
    for fmt in ("%d-%m-%Y-%H%M%S", "%d-%m-%Y"):
        try:
            return datetime.strptime(suffix, fmt)
        except ValueError:
            continue
    return datetime.min


def source_files():
    return sorted(
        (
            path
            for path in RESULTS_DIR.glob("analyzed-*.json")
            if path.name != OUTPUT_PATH.name
        ),
        key=analyzed_sort_key,
    )


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{json.dumps(payload, indent=2, sort_keys=True)}\n")


def quarantine_unreadable(name, payload):
    target = UNREADABLE_DIR / f"{safe_name(name)}.json"
    write_json(target, payload)
    return target


def validate_record(source_file, trade_key, record):
    if not isinstance(record, dict):
        raise ValueError("record is not a JSON object")
    if not isinstance(record.get("pre-trade"), dict):
        raise ValueError("record is missing pre-trade object")
    if not isinstance(record.get("post-trade"), dict):
        raise ValueError("record is missing post-trade object")
    if not trade_key:
        raise ValueError("trade key is blank")
    return {
        "source_file": source_file.name,
        "trade_key": trade_key,
        "record": record,
    }


def main():
    if DUPLICATES_DIR.exists():
        shutil.rmtree(DUPLICATES_DIR)
    DUPLICATES_DIR.mkdir(parents=True, exist_ok=True)

    records_by_key = defaultdict(list)
    unreadable = []
    files = source_files()

    for source in files:
        try:
            payload = json.loads(source.read_text())
        except Exception as error:
            target = quarantine_unreadable(
                source.name,
                {
                    "type": "source_file",
                    "source_file": source.name,
                    "error": str(error),
                },
            )
            unreadable.append(
                {
                    "type": "source_file",
                    "source_file": source.name,
                    "error": str(error),
                    "quarantine_path": str(target.relative_to(ROOT)),
                }
            )
            continue

        if not isinstance(payload, dict):
            target = quarantine_unreadable(
                source.name,
                {
                    "type": "source_file",
                    "source_file": source.name,
                    "error": "top-level JSON value is not an object",
                    "payload": payload,
                },
            )
            unreadable.append(
                {
                    "type": "source_file",
                    "source_file": source.name,
                    "error": "top-level JSON value is not an object",
                    "quarantine_path": str(target.relative_to(ROOT)),
                }
            )
            continue

        for trade_key, record in payload.items():
            try:
                records_by_key[trade_key].append(validate_record(source, trade_key, record))
            except Exception as error:
                target = quarantine_unreadable(
                    f"{source.stem}-{trade_key}",
                    {
                        "type": "trade_record",
                        "source_file": source.name,
                        "trade_key": trade_key,
                        "error": str(error),
                        "payload": record,
                    },
                )
                unreadable.append(
                    {
                        "type": "trade_record",
                        "source_file": source.name,
                        "trade_key": trade_key,
                        "error": str(error),
                        "quarantine_path": str(target.relative_to(ROOT)),
                    }
                )

    combined = {}
    duplicate_entries = []

    for trade_key in sorted(records_by_key):
        versions = records_by_key[trade_key]
        if len(versions) == 1:
            combined[trade_key] = versions[0]["record"]
            continue

        duplicate_dir = DUPLICATES_DIR / safe_name(trade_key)
        duplicate_sources = []
        for version in versions:
            source_name = version["source_file"]
            target = duplicate_dir / source_name
            write_json(target, version["record"])
            duplicate_sources.append(
                {
                    "source_file": source_name,
                    "quarantine_path": str(target.relative_to(ROOT)),
                }
            )
        duplicate_entries.append(
            {
                "trade_key": trade_key,
                "sources": duplicate_sources,
            }
        )

    write_json(OUTPUT_PATH, combined)
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_files": [path.name for path in files],
        "combined_output": str(OUTPUT_PATH.relative_to(ROOT)),
        "combined_records": len(combined),
        "duplicate_keys": len(duplicate_entries),
        "duplicates": duplicate_entries,
        "unreadable_items": len(unreadable),
        "unreadable": unreadable,
    }
    write_json(DUPLICATES_DIR / "manifest.json", manifest)

    print(
        f"Wrote {OUTPUT_PATH.relative_to(ROOT)} with {len(combined)} records; "
        f"quarantined {len(duplicate_entries)} duplicate keys and {len(unreadable)} unreadable items."
    )


if __name__ == "__main__":
    main()
