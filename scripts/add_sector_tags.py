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

from scripts.reorder_trade_records import ordered_record


MAG7_TICKERS = {
    "AAPL",
    "AMZN",
    "GOOG",
    "GOOGL",
    "META",
    "MSFT",
    "NVDA",
    "TSLA",
}


TECH_TICKERS = {
    # Mag 7 / mega-cap platform and AI leaders.
    *MAG7_TICKERS,
    # Semiconductors, hardware, infrastructure, networking, and electronics.
    "AMD",
    "ANET",
    "APH",
    "AVGO",
    "AXTI",
    "CSCO",
    "ENVX",
    "GLW",
    "HPE",
    "LITE",
    "MCHP",
    "MRVL",
    "MU",
    "OKLO",
    "ORCL",
    "QBTS",
    "QNCX",
    "QUBT",
    "RMBS",
    "SLAB",
    "SMCI",
    "TSM",
    "U",
    "VSAT",
    # Software, cloud, cybersecurity, internet, digital platforms, and AI apps.
    "AI",
    "ALIT",
    "APLD",
    "BB",
    "BIDU",
    "BILL",
    "COUR",
    "CRNC",
    "CRWV",
    "CSGP",
    "DASH",
    "DT",
    "FROG",
    "FSLY",
    "FTNT",
    "IONQ",
    "LUMN",
    "MTCH",
    "NOW",
    "OKTA",
    "OPEN",
    "PATH",
    "PLTR",
    "S",
    "SABR",
    "SE",
    "SHOP",
    "SNAP",
    "SOFI",
    "SOUN",
    "STUB",
    "XYZ",
    "YELP",
    # Fintech, crypto infrastructure, and digital assets.
    "BMNR",
    "BTDR",
    "CIFR",
    "COIN",
    "CORZ",
    "CRCL",
    "ETH",
    "HIVE",
    "HOOD",
    "IREN",
    "MSTR",
    "RIOT",
    # Automation, autonomy, space connectivity, and advanced mobility tech.
    "ACHR",
    "ASTS",
    "JOBY",
    "KDK",
    "LAES",
    "PONY",
}


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sector_object(ticker: str) -> dict[str, Any]:
    tags = []
    if ticker in TECH_TICKERS:
        tags.append("tech")
    if ticker in MAG7_TICKERS:
        tags.append("mag7")
    return {
        "tags": tags,
        "classification": {
            "method": "ticker_map",
            "version": "sector-tags-v1",
            "notes": "Project-maintained tag set for broad technology and Magnificent 7 exposure.",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Add sector tag objects to canonical trade records.")
    parser.add_argument("--records-dir", default="results/trades")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    records_dir = Path(args.records_dir)
    if not records_dir.is_absolute():
        records_dir = ROOT / records_dir
    status_path = ROOT / "results" / "job_status" / "add_sector_tags.json"
    status_path.parent.mkdir(parents=True, exist_ok=True)

    records = sorted(records_dir.glob("*.json"))
    changed = []
    tag_counts: dict[str, int] = {}
    errors = []
    started_at = iso_now()

    for path in records:
        try:
            record = json.loads(path.read_text())
            ticker = str(record.get("ticker") or "").upper()
            record["sector"] = sector_object(ticker)
            for tag in record["sector"]["tags"]:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
            new_text = json.dumps(ordered_record(record), indent=2, ensure_ascii=False) + "\n"
            if new_text != path.read_text():
                changed.append(str(path.relative_to(ROOT)))
                if not args.dry_run:
                    tmp_path = path.with_suffix(path.suffix + ".tmp")
                    tmp_path.write_text(new_text)
                    tmp_path.replace(path)
        except Exception as exc:
            errors.append({"path": str(path.relative_to(ROOT)), "error": str(exc)})

    status = {
        "job": "add_sector_tags",
        "started_at": started_at,
        "finished_at": iso_now(),
        "records_dir": str(records_dir.relative_to(ROOT)),
        "record_count": len(records),
        "changed": len(changed),
        "tag_counts": dict(sorted(tag_counts.items())),
        "tech_ticker_count": len(TECH_TICKERS),
        "mag7_ticker_count": len(MAG7_TICKERS),
        "errors": errors,
        "last_status": "finished" if not errors else "finished_with_errors",
        "dry_run": args.dry_run,
    }
    status_path.write_text(json.dumps(status, indent=2, sort_keys=True) + "\n")
    print(json.dumps(status, indent=2, sort_keys=True))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
