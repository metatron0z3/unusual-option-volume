from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from uov_mcp.config import UovConfig


AGENT_PATH = ROOT / "agents" / "derivatives_trade_analyst.agent.json"
OUTPUT_DIR = ROOT / "results" / "agent_analysis" / "derivatives_trade_analyst"


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def compact_trade_record(record: dict[str, Any]) -> dict[str, Any]:
    """Keep the full semantic record, but drop large unrelated source metadata from the prompt payload."""
    keys = [
        "ticker",
        "trade_key",
        "trades",
        "primary_trade_date",
        "pre_trade_analysis",
        "underlying",
        "uuid",
        "video_release_date",
        "post_trade",
        "price_action_snapshots",
        "snapshot_limitations",
    ]
    return {key: record[key] for key in keys if key in record}


def system_instructions(agent: dict[str, Any]) -> str:
    sections = [
        f"Agent name: {agent['name']} v{agent['version']}",
        "Purpose: " + agent["purpose"],
        "Instructions:",
        *[f"- {item}" for item in agent["instructions"]],
        "Analysis checklist:",
        *[f"- {item}" for item in agent["analysis_checklist"]],
        "Safety and scope:",
        *[f"- {item}" for item in agent["safety_and_scope"]],
    ]
    return "\n".join(sections)


def analyze_trade(record_path: Path, *, model: str | None = None) -> dict[str, Any]:
    from openai import OpenAI

    agent = load_json(AGENT_PATH)
    record = load_json(record_path)
    selected_model = model or os.environ.get("UOV_DERIVATIVES_AGENT_MODEL") or agent["model_default"]
    client = OpenAI()
    payload = {
        "agent": {
            "name": agent["name"],
            "version": agent["version"],
            "output_contract": agent["output_contract"],
        },
        "trade_record": compact_trade_record(record),
    }
    response = client.responses.create(
        model=selected_model,
        input=[
            {"role": "system", "content": system_instructions(agent)},
            {
                "role": "user",
                "content": (
                    "Analyze this canonical unusual-options trade record. "
                    "Return only valid JSON matching the output contract.\n\n"
                    + json.dumps(payload, indent=2, ensure_ascii=False)
                ),
            },
        ],
    )
    analysis = json.loads(response.output_text)
    return {
        "generated_at": iso_now(),
        "agent": {"name": agent["name"], "version": agent["version"], "model": selected_model},
        "source_record": str(record_path.relative_to(ROOT)),
        "analysis": analysis,
    }


def trade_record_paths(args: argparse.Namespace) -> list[Path]:
    records_dir = ROOT / "results" / "trades"
    if args.trade_key:
        return [records_dir / f"{args.trade_key}.json"]
    paths = sorted(records_dir.glob("*.json"))
    if args.limit is not None:
        paths = paths[: args.limit]
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the OpenAI derivatives trade analyst agent.")
    parser.add_argument("--trade-key", help="Analyze one trade key, e.g. AAPL-2025-08-07.")
    parser.add_argument("--all", action="store_true", help="Analyze all trade records.")
    parser.add_argument("--limit", type=int, help="Analyze the first N sorted trade records.")
    parser.add_argument("--model", help="Override the agent default model.")
    args = parser.parse_args()

    UovConfig.load()
    if not args.trade_key and not args.all and args.limit is None:
        parser.error("Provide --trade-key, --all, or --limit.")
    if not os.environ.get("OPENAI_API_KEY") and not os.environ.get("OPENAI_ADMIN_KEY"):
        raise SystemExit("OPENAI_API_KEY or OPENAI_ADMIN_KEY is required.")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    status_path = ROOT / "results" / "job_status" / "derivatives_trade_analyst.json"
    paths = trade_record_paths(args)
    results = []
    errors = []
    started_at = iso_now()
    for index, path in enumerate(paths, start=1):
        status_path.write_text(
            json.dumps(
                {
                    "job": "derivatives_trade_analyst",
                    "started_at": started_at,
                    "updated_at": iso_now(),
                    "processed": index - 1,
                    "total": len(paths),
                    "last_record": str(path.relative_to(ROOT)),
                    "last_status": "running",
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        try:
            artifact = analyze_trade(path, model=args.model)
            out_path = OUTPUT_DIR / f"{path.stem}-analysis.json"
            out_path.write_text(json.dumps(artifact, indent=2, ensure_ascii=False, sort_keys=False) + "\n")
            results.append(str(out_path.relative_to(ROOT)))
        except Exception as exc:
            errors.append({"record": str(path.relative_to(ROOT)), "error": str(exc)})

    final_status = {
        "job": "derivatives_trade_analyst",
        "started_at": started_at,
        "finished_at": iso_now(),
        "processed": len(paths),
        "outputs": results,
        "errors": errors,
        "last_status": "finished" if not errors else "finished_with_errors",
    }
    status_path.write_text(json.dumps(final_status, indent=2, sort_keys=True) + "\n")
    print(json.dumps(final_status, indent=2, sort_keys=True))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
