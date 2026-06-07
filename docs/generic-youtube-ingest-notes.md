# Generic YouTube Ingest Notes

These notes capture what should move back to `master` as a generic `youtube_ingest_mcp` template after the UOA-specific branch stabilizes.

## Generic Pieces

- URL classification for video, playlist, and channel URLs.
- `yt-dlp` metadata/media download.
- Manifest-first artifact layout.
- Audio extraction with ffmpeg.
- Transcript generation with provider-selectable transcription.
- Frame capture at configurable intervals.
- MCP resource exposure for manifests, transcripts, frames, and prompt files.
- Configurable local path layout.

## UOA-Specific Pieces To Keep Out Of Generic Template

- Ticker/date identity rules.
- Options contract extraction prompts.
- Canonical trade record schema.
- Quarantine categories tied to trade identity.
- Pre-trade chart windows and OHLCV market data assumptions.

## Template Design Notes

- Prefer deterministic run IDs based on source video ID when available.
- Never require downstream tools to parse file or folder names.
- Keep ingestion artifacts separated from domain-specific records.
- Make every transform write a manifest with input paths, output paths, provider/version metadata, and limitations.
