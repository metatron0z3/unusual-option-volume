from __future__ import annotations

from pathlib import Path
from typing import Any

from .analysis import extract_trade_record as extract_record_from_manifest
from .charts import generate_pre_trade_charts
from .channel_inventory import build_channel_inventory, ingest_channel_inventory_queue
from .config import UovConfig
from .ingest import ingest_youtube_url
from .jsonio import read_json
from .migration import list_quarantined_records as list_quarantine_manifest
from .migration import migrate_existing_records as migrate_existing_records_impl
from .schema import validate_trade_record as validate_trade_record_impl
from .store import TradeStore


config = UovConfig.load()
store = TradeStore(config)

try:
    from mcp.server.fastmcp import FastMCP
except Exception as error:  # pragma: no cover
    FastMCP = None
    _IMPORT_ERROR = error
else:
    _IMPORT_ERROR = None


if FastMCP is not None:
    mcp = FastMCP("uoa-youtube-ingest")

    @mcp.tool()
    def ingest_youtube_video(url: str) -> list[dict[str, Any]]:
        return ingest_youtube_url(url, config=config)

    @mcp.tool()
    def ingest_youtube_playlist(url: str) -> list[dict[str, Any]]:
        return ingest_youtube_url(url, config=config)

    @mcp.tool()
    def ingest_youtube_channel(url: str) -> list[dict[str, Any]]:
        return ingest_youtube_url(url, config=config)

    @mcp.tool()
    def ingest_new_channel_videos(url: str | None = None) -> list[dict[str, Any]]:
        if url:
            config.raw.setdefault("youtube", {})["channel_url"] = url
        build_channel_inventory(config=config)
        result = ingest_channel_inventory_queue(config=config, execute=True)
        return result["results"]

    @mcp.tool()
    def build_channel_inventory_tool(source: str = "auto", older_than_days: int = 365) -> dict[str, Any]:
        return build_channel_inventory(config=config, source=source, older_than_days=older_than_days)

    @mcp.tool()
    def queue_channel_ingest(limit: int | None = None, include_older: bool = True) -> dict[str, Any]:
        return ingest_channel_inventory_queue(config=config, execute=False, limit=limit, include_older=include_older)

    @mcp.tool()
    def extract_trade_record(manifest_path: str) -> dict[str, Any]:
        return extract_record_from_manifest(Path(manifest_path), config=config)

    @mcp.tool()
    def validate_trade_record(record: dict[str, Any]) -> list[str]:
        return validate_trade_record_impl(record)

    @mcp.tool()
    def list_trade_records() -> list[str]:
        return store.list_keys()

    @mcp.tool()
    def get_trade_record(trade_key: str) -> dict[str, Any]:
        return store.get(trade_key)

    @mcp.tool()
    def regenerate_pre_trade_charts(trade_key: str) -> dict[str, Any]:
        record = store.get(trade_key)
        result = generate_pre_trade_charts(record, config)
        store.save(record)
        return result

    @mcp.tool()
    def migrate_existing_records(input_path: str | None = None) -> dict[str, Any]:
        return migrate_existing_records_impl(Path(input_path) if input_path else None, config=config)

    @mcp.tool()
    def list_quarantined_records() -> dict[str, Any]:
        return list_quarantine_manifest(config)

    @mcp.tool()
    def approve_or_update_quarantined_record(quarantine_path: str, updated_record: dict[str, Any]) -> dict[str, Any]:
        errors = validate_trade_record_impl(updated_record)
        if errors:
            return {"saved": False, "errors": errors}
        path = store.save(updated_record)
        return {"saved": True, "record_path": str(path.relative_to(config.root)), "quarantine_path": quarantine_path}

    @mcp.resource("uoa://trades")
    def trade_records_index() -> list[str]:
        return store.list_keys()

    @mcp.resource("uoa://trades/{trade_key}")
    def trade_record_resource(trade_key: str) -> dict[str, Any]:
        return store.get(trade_key)

    @mcp.resource("uoa://manifests/{run_id}")
    def run_manifest_resource(run_id: str) -> dict[str, Any]:
        return read_json(config.path("paths", "ingest_dir") / run_id / "run_manifest.json")

    @mcp.resource("uoa://transcripts/{run_id}")
    def transcript_resource(run_id: str) -> Any:
        return read_json(config.path("paths", "ingest_dir") / run_id / "transcript.json")

    @mcp.resource("uoa://frames/{run_id}")
    def frame_artifacts_resource(run_id: str) -> list[str]:
        frames_dir = config.path("paths", "ingest_dir") / run_id / "frames"
        return [str(path.relative_to(config.root)) for path in sorted(frames_dir.glob("*.jpg"))]

    @mcp.resource("uoa://charts/{trade_key}")
    def pre_trade_charts_resource(trade_key: str) -> dict[str, Any]:
        record = store.get(trade_key)
        return record.get("pre_trade_analysis", {}).get("charts", {})

    @mcp.resource("uoa://quarantine/review")
    def quarantine_review_resource() -> dict[str, Any]:
        return list_quarantine_manifest(config)

    @mcp.resource("uoa://channel/inventory")
    def channel_inventory_resource() -> dict[str, Any]:
        return read_json(config.root / "results" / "channel_inventory.json")

    @mcp.resource("uoa://prompts/{name}")
    def prompt_resource(name: str) -> str:
        return (config.path("paths", "prompt_dir") / name).read_text()


def main() -> None:
    if FastMCP is None:
        raise SystemExit(f"mcp is not installed or failed to import: {_IMPORT_ERROR}")
    mcp.run()


if __name__ == "__main__":
    main()
