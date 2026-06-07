import subprocess
import sys
from pathlib import Path

import typer

app = typer.Typer(help="Unusual Option Volume pipeline CLI.")

ROOT = Path(__file__).parent


def _run(script: str, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / script), *args],
        cwd=ROOT,
    )
    if result.returncode != 0:
        raise typer.Exit(result.returncode)


@app.command()
def ingest(url: str = typer.Argument(..., help="YouTube playlist URL")):
    """Run the ingest pipeline (download → extract → transcribe → frames → rename → consolidate → archive)."""
    _run("run_ingest.py", url)


@app.command()
def download(url: str = typer.Argument(..., help="YouTube playlist URL")):
    """Download videos from a YouTube playlist."""
    _run("download_playlist.py", url)


@app.command()
def extract():
    """Extract audio from downloaded MP4 files."""
    _run("extract_audio.py")


@app.command()
def transcribe():
    """Transcribe extracted audio files to JSON."""
    _run("transcribe.py")


@app.command()
def frames():
    """Extract video frames into z2LLM folders."""
    _run("build_frames.py")


@app.command()
def rename():
    """Rename z2LLM folders to TICKER-DD-MM-YYYY format."""
    _run("rename_folders.py")


@app.command()
def consolidate():
    """Merge all transcripts into a single dated JSON."""
    _run("consolidate.py")


@app.command()
def archive():
    """Archive raw MP4 and MP3 files."""
    _run("archive.py")


@app.command()
def notebook():
    """Generate and execute the analysis Jupyter notebook."""
    _run("build_analysis_notebook.py")


@app.command("ingest-url")
def ingest_url(
    url: str = typer.Argument(..., help="YouTube video, playlist, or channel URL"),
    no_transcript: bool = typer.Option(False, help="Skip transcript generation."),
    no_frames: bool = typer.Option(False, help="Skip frame capture."),
):
    """Manifest-based ingest for the UOA MCP workflow."""
    from uov_mcp.ingest import ingest_youtube_url

    manifests = ingest_youtube_url(url, transcribe=not no_transcript, frames=not no_frames)
    for manifest in manifests:
        typer.echo(manifest["artifacts"]["manifest_path"])


@app.command("extract-trade")
def extract_trade(manifest_path: str = typer.Argument(..., help="Path to a run_manifest.json file")):
    """Run UOA initial trade extraction for one manifest."""
    from pathlib import Path

    from uov_mcp.analysis import extract_trade_record

    record = extract_trade_record(Path(manifest_path))
    typer.echo(record["trade_key"])


@app.command("migrate-existing")
def migrate_existing(
    input_path: str | None = typer.Option(None, help="Legacy analyzed JSON path. Defaults to results/analyzed-combined.json."),
    skip_charts: bool = typer.Option(False, help="Do not generate pre-trade charts during migration."),
):
    """Migrate legacy analyzed JSON into canonical records or quarantine."""
    from pathlib import Path

    from uov_mcp.migration import migrate_existing_records

    manifest = migrate_existing_records(Path(input_path) if input_path else None, generate_charts=not skip_charts)
    typer.echo(
        f"clean={manifest['clean_records']} review_required={manifest['review_required']}"
    )


@app.command("list-records")
def list_records():
    """List canonical UOA trade keys."""
    from uov_mcp.store import TradeStore

    for key in TradeStore().list_keys():
        typer.echo(key)


@app.command("show-record")
def show_record(trade_key: str = typer.Argument(..., help="Canonical trade key, e.g. TSLA-2026-01-06")):
    """Print one canonical UOA trade record."""
    import json

    from uov_mcp.store import TradeStore

    typer.echo(json.dumps(TradeStore().get(trade_key), indent=2, sort_keys=True))


@app.command("pre-trade-charts")
def pre_trade_charts(trade_key: str = typer.Argument(..., help="Canonical trade key, e.g. TSLA-2026-01-06")):
    """Regenerate six-week and three-month pre-trade charts for one clean record."""
    from uov_mcp.charts import generate_pre_trade_charts
    from uov_mcp.store import TradeStore

    store = TradeStore()
    record = store.get(trade_key)
    result = generate_pre_trade_charts(record)
    store.save(record)
    typer.echo(result)


@app.command("coverage")
def coverage(
    mapping_path: str | None = typer.Option(None, help="Video mapping JSON path. Defaults to results/video_json_mapping.json."),
):
    """Build unique-video analysis coverage from archived video mappings."""
    from pathlib import Path

    from uov_mcp.coverage import build_video_analysis_coverage

    payload = build_video_analysis_coverage(Path(mapping_path) if mapping_path else None)
    typer.echo(
        " ".join(
            [
                f"unique={payload['unique_video_count']}",
                f"canonical={payload['canonical_count']}",
                f"review={payload['needs_review_count']}",
                f"needs_analysis={payload['needs_analysis_count']}",
            ]
        )
    )


@app.command("backfill-analysis")
def backfill_analysis(
    coverage_path: str | None = typer.Option(None, help="Coverage JSON path. Defaults to results/video_analysis_coverage.json."),
    limit: int | None = typer.Option(None, help="Maximum needs-analysis items to process."),
    charts: bool = typer.Option(False, help="Generate pre-trade charts while backfilling."),
):
    """Backfill canonical records from coverage needs-analysis items."""
    from pathlib import Path

    from uov_mcp.backfill import process_coverage_needs_analysis

    payload = process_coverage_needs_analysis(
        Path(coverage_path) if coverage_path else None,
        generate_charts=charts,
        limit=limit,
    )
    typer.echo(
        " ".join(
            [
                f"input={payload['input_items']}",
                f"processed={payload['processed_count']}",
                f"review={payload['review_required']}",
            ]
        )
    )


@app.command("rebuild-review")
def rebuild_review():
    """Rebuild quarantine review_manifest.json from quarantine files."""
    from uov_mcp.migration import rebuild_quarantine_review_manifest

    payload = rebuild_quarantine_review_manifest()
    typer.echo(f"review_required={payload['review_required']}")


@app.command("channel-inventory")
def channel_inventory(
    source: str = typer.Option("auto", help="Inventory source: auto, youtube_api, or ytdlp."),
    older_than_days: int = typer.Option(365, help="Classify unprocessed public trade videos older than this many days separately."),
):
    """Build a complete channel inventory and classify ingest status."""
    from uov_mcp.channel_inventory import build_channel_inventory

    payload = build_channel_inventory(source=source, older_than_days=older_than_days)
    typer.echo(f"videos={payload['video_count']} status_counts={payload['status_counts']}")


@app.command("sync-channel")
def sync_channel(
    execute: bool = typer.Option(False, help="Actually ingest queued videos. Without this, only writes the queue."),
    limit: int | None = typer.Option(None, help="Maximum queued videos to process."),
    include_older: bool = typer.Option(True, help="Include older unprocessed trade videos in the queue."),
):
    """Queue or ingest public trade-related channel videos not already analyzed."""
    from uov_mcp.channel_inventory import ingest_channel_inventory_queue

    payload = ingest_channel_inventory_queue(execute=execute, limit=limit, include_older=include_older)
    typer.echo(f"queued={payload['queued_count']} execute={payload['execute']}")


@app.command("analyze-channel-queue")
def analyze_channel_queue(
    queue_path: str | None = typer.Option(None, help="Queue JSON path. Defaults to results/channel_ingest_queue.json."),
    limit: int | None = typer.Option(None, help="Maximum queued items to analyze."),
):
    """Analyze already-ingested channel queue manifests."""
    from pathlib import Path

    from uov_mcp.channel_inventory import analyze_channel_ingest_queue

    payload = analyze_channel_ingest_queue(queue_path=Path(queue_path) if queue_path else None, limit=limit)
    typer.echo(
        " ".join(
            [
                f"processed={payload['processed_count']}",
                f"records={payload['record_count']}",
                f"errors={payload['error_count']}",
            ]
        )
    )


@app.command("price-action-snapshots")
def price_action_snapshots(
    limit: int | None = typer.Option(None, help="Maximum canonical trade records to process."),
):
    """Generate one-day price-action snapshot charts for canonical trade records."""
    from uov_mcp.store import TradeStore
    from uov_mcp.charts import generate_price_action_snapshots

    store = TradeStore()
    keys = store.list_keys()
    if limit is not None:
        keys = keys[:limit]
    for key in keys:
        record = store.get(key)
        generate_price_action_snapshots(record)
        store.save(record)
    typer.echo(f"processed={len(keys)}")


@app.command("tech-mag7-lifecycle-analysis")
def tech_mag7_lifecycle_analysis(
    model: str = typer.Option("gpt-5.5", help="OpenAI model to use."),
    reasoning_effort: str = typer.Option("high", help="Reasoning effort: minimal, low, medium, or high."),
    limit: int | None = typer.Option(None, help="Analyze only the first N matching records."),
    background: bool = typer.Option(True, help="Run detached in the background."),
):
    """Analyze tech/mag7 option lifecycle opportunities with the derivatives trade analyst agent."""
    if reasoning_effort not in {"minimal", "low", "medium", "high"}:
        raise typer.BadParameter("reasoning_effort must be one of: minimal, low, medium, high")
    script = (
        "agents/start_tech_mag7_lifecycle_analysis.py"
        if background
        else "agents/run_tech_mag7_lifecycle_analysis.py"
    )
    args = ["--model", model, "--reasoning-effort", reasoning_effort]
    if limit is not None:
        args.extend(["--limit", str(limit)])
    _run(script, *args)


@app.command("tos-request-manifest")
def tos_request_manifest(
    tech_mag7_only: bool = typer.Option(True, help="Only include trades tagged tech or mag7."),
    limit: int | None = typer.Option(None, help="Maximum trade requests to include."),
):
    """Build a Thinkorswim MCP request manifest for option lifecycle collection."""
    from uov_mcp.thinkorswim_bridge import build_trade_lifecycle_request_manifest

    tags = {"tech", "mag7"} if tech_mag7_only else None
    payload = build_trade_lifecycle_request_manifest(tags_any=tags, limit=limit)
    typer.echo(f"path={payload['path']} count={payload['count']}")


@app.command("tos-import-lifecycle")
def tos_import_lifecycle(
    export_path: str = typer.Argument(..., help="Path to a Thinkorswim MCP lifecycle export JSON."),
):
    """Import Thinkorswim MCP lifecycle data into sidecar project JSON files."""
    from pathlib import Path

    from uov_mcp.thinkorswim_bridge import import_trade_lifecycle_export

    payload = import_trade_lifecycle_export(Path(export_path))
    typer.echo(f"records_written={payload['records_written']} errors={len(payload['errors'])}")


@app.command("tos-validate-trades")
def tos_validate_trades(
    trade_key: str | None = typer.Option(None, help="Validate one trade key. Defaults to all imported Thinkorswim records."),
    limit: int | None = typer.Option(None, help="Maximum imported records to validate."),
):
    """Validate extracted UOA trades against imported Thinkorswim market-data evidence."""
    from uov_mcp.trade_validation import validate_all_available, validate_trade_key

    if trade_key:
        payload = validate_trade_key(trade_key)
        typer.echo(f"trade_key={payload['trade_key']} status={payload['status']} confidence={payload['confidence']}")
    else:
        payload = validate_all_available(limit=limit)
        typer.echo(
            f"records_validated={payload['records_validated']} "
            f"errors={len(payload['errors'])} "
            f"status_counts={payload['status_counts']}"
        )


@app.command("tos-list-tools")
def tos_list_tools():
    """Launch the configured Thinkorswim MCP server and list exposed tools."""
    from uov_mcp.thinkorswim_bridge import list_thinkorswim_tools_sync

    for tool in list_thinkorswim_tools_sync():
        typer.echo(tool)


if __name__ == "__main__":
    app()
