from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from uov_mcp.config import UovConfig
from uov_mcp.ingest import ingest_youtube_url
from uov_mcp.jsonio import read_json, write_json


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest the older unresolved backlog for the UOA channel.")
    parser.add_argument("--limit", type=int, default=40, help="Maximum number of older backlog videos to ingest.")
    args = parser.parse_args()

    config = UovConfig.load()
    status_path = config.root / "results" / "job_status" / f"older_backlog_{args.limit}.json"
    write_json(
        status_path,
        {
            "job": "process_older_backlog",
            "started_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "limit": args.limit,
            "processed": 0,
            "last_video_id": None,
            "last_status": "starting",
        },
    )
    inventory = read_json(config.root / "results" / "channel_inventory.json")
    queue = [
        entry
        for entry in inventory.get("entries", [])
        if entry.get("ingest_status") == "older_uningested_public_trade"
    ]
    queue.sort(
        key=lambda entry: (
            str(entry.get("published_at") or "9999-12-31"),
            str(entry.get("youtube_video_id") or ""),
        )
    )
    items = queue[: args.limit]
    results = []
    for index, item in enumerate(items, start=1):
        write_json(
            status_path,
            {
                "job": "process_older_backlog",
                "started_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "limit": args.limit,
                "processed": index - 1,
                "last_video_id": item["youtube_video_id"],
                "last_status": "running",
            },
        )
        try:
            manifests = ingest_youtube_url(item["youtube_url"], config=config)
            results.append(
                {
                    "youtube_video_id": item["youtube_video_id"],
                    "youtube_url": item["youtube_url"],
                    "title": item["title"],
                    "status": "ok",
                    "manifests": [m["artifacts"]["manifest_path"] for m in manifests],
                }
            )
        except Exception as exc:
            results.append(
                {
                    "youtube_video_id": item["youtube_video_id"],
                    "youtube_url": item["youtube_url"],
                    "title": item["title"],
                    "status": "error",
                    "error": str(exc),
                }
            )
        write_json(
            status_path,
            {
                "job": "process_older_backlog",
                "started_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "limit": args.limit,
                "processed": index,
                "last_video_id": item["youtube_video_id"],
                "last_status": results[-1]["status"],
            },
        )

    manifest = {
        "batch": f"older_backlog_{args.limit}_{datetime.now(UTC).date().isoformat()}",
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "count": len(items),
        "results": results,
    }
    out_path = config.root / "results" / f"older_backlog_{args.limit}_{datetime.now(UTC).date().isoformat()}.json"
    write_json(out_path, manifest)
    write_json(
        status_path,
        {
            "job": "process_older_backlog",
            "started_at": manifest["generated_at"],
            "finished_at": manifest["generated_at"],
            "limit": args.limit,
            "processed": len(items),
            "last_video_id": results[-1]["youtube_video_id"] if results else None,
            "last_status": "finished",
            "output": str(out_path.relative_to(config.root)),
        },
    )
    print(json.dumps({"batch": manifest["batch"], "count": manifest["count"], "output": str(out_path.relative_to(config.root))}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
