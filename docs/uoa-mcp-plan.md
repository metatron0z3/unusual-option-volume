# UOA MCP Implementation Plan

This branch turns the existing unusual-option-volume scripts into a local MCP server focused on ingesting a YouTube channel about unusual options activity.

## Current Scope

- Ingest YouTube videos, playlists, and channels with metadata and media artifacts.
- Persist run manifests so downstream steps do not infer identity from titles or folder names.
- Extract transcripts and frames.
- Analyze the initial trade setup only.
- Generate pre-trade daily OHLCV charts for six weeks and three months before the primary trade date.
- Quarantine records that lack a confident ticker/date identity.
- Expose records, manifests, transcripts, selected frames, charts, quarantine manifests, and prompt versions through MCP.

## Non-Goals For This Branch

- Post-trade profitability analysis.
- Silent guessing when ticker/date evidence is ambiguous.
- Title-keyed canonical JSON.

## Local Workflows

```bash
uov ingest-url "https://www.youtube.com/watch?v=..."
uov extract-trade path/to/run_manifest.json
uov migrate-existing
uov list-records
uov-mcp
```

## Canonical Identity

Each clean record is keyed as `TICKER-YYYY-MM-DD`, where the date is the primary trade date discussed in the video. Each record also has a deterministic UUIDv5 generated from:

- `youtube_video_id`
- `ticker`
- `primary_trade_date`

Both `primary_trade_date` and `video_release_date` are preserved.

## Review Points

Records are quarantined when identity evidence is missing, conflicting, or low confidence:

- `results/quarantine/missing_ticker/`
- `results/quarantine/missing_trade_date/`
- `results/quarantine/conflicting_identity/`
- `results/quarantine/low_confidence/`

The review manifest at `results/quarantine/review_manifest.json` lists the records that need human confirmation.
