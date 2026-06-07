from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from uov_mcp.charts import generate_price_action_snapshots
from uov_mcp.config import UovConfig
from uov_mcp.jsonio import write_json
from uov_mcp.store import TradeStore


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate price-action snapshot charts for canonical trade records.")
    parser.add_argument("--limit", type=int, default=None, help="Maximum records to process.")
    args = parser.parse_args()

    config = UovConfig.load()
    status_path = config.root / "results" / "job_status" / "price_action_snapshots.json"
    store = TradeStore(config)
    keys = store.list_keys()
    if args.limit is not None:
        keys = keys[: args.limit]

    results = []
    write_json(
        status_path,
        {
            "job": "generate_price_action_snapshots",
            "started_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "limit": args.limit,
            "processed": 0,
            "last_trade_key": None,
            "last_status": "starting",
        },
    )
    for index, key in enumerate(keys, start=1):
        record = store.get(key)
        write_json(
            status_path,
            {
                "job": "generate_price_action_snapshots",
                "started_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "limit": args.limit,
                "processed": index - 1,
                "last_trade_key": key,
                "last_status": "running",
            },
        )
        result = generate_price_action_snapshots(record, config=config)
        store.save(record)
        results.append(
            {
                "trade_key": key,
                "snapshot": result["snapshot"],
                "limitations": result["limitations"],
            }
        )
        write_json(
            status_path,
            {
                "job": "generate_price_action_snapshots",
                "started_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "limit": args.limit,
                "processed": index,
                "last_trade_key": key,
                "last_status": "running",
            },
        )

    manifest = {
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "processed_count": len(keys),
        "results": results,
    }
    out_path = config.root / "results" / "price_action_snapshots_manifest.json"
    write_json(out_path, manifest)
    write_json(
        status_path,
        {
            "job": "generate_price_action_snapshots",
            "started_at": manifest["generated_at"],
            "finished_at": manifest["generated_at"],
            "limit": args.limit,
            "processed": len(keys),
            "last_trade_key": keys[-1] if keys else None,
            "last_status": "finished",
            "output": str(out_path.relative_to(config.root)),
        },
    )
    print(json.dumps({"processed_count": len(keys), "output": str(out_path.relative_to(config.root))}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
