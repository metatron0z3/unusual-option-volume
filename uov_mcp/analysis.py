from __future__ import annotations

from pathlib import Path
from typing import Any

from .analyzers.openai_provider import OpenAIAnalyzer
from .charts import generate_pre_trade_charts
from .config import UovConfig
from .jsonio import read_json
from .schema import iso_now, normalize_record_identity, validate_trade_record
from .store import TradeStore


def provider_for(config: UovConfig):
    if config.analysis_provider == "openai":
        return OpenAIAnalyzer(config)
    raise ValueError(f"Unsupported analyzer provider: {config.analysis_provider}")


def frame_paths(config: UovConfig, manifest: dict[str, Any]) -> list[Path]:
    frames_dir = config.root / manifest["artifacts"]["frames_dir"]
    return sorted(frames_dir.glob("*.jpg")) if frames_dir.exists() else []


def extract_trade_record(manifest_path: Path, *, config: UovConfig | None = None, save: bool = True) -> dict[str, Any]:
    config = config or UovConfig.load()
    manifest_path = manifest_path if manifest_path.is_absolute() else config.root / manifest_path
    manifest = read_json(manifest_path)
    transcript = read_json(config.root / manifest["artifacts"]["transcript_path"])
    provider = provider_for(config)
    record = provider.extract_trade_record(manifest, transcript, frame_paths(config, manifest))
    record.setdefault("source_video", {})
    record["source_video"].update(
        {
            "youtube_video_id": manifest.get("youtube_video_id"),
            "youtube_url": manifest.get("youtube_url"),
            "channel_id": manifest.get("channel_id"),
            "channel_name": manifest.get("channel_name"),
            "video_title": manifest.get("video_title"),
        }
    )
    record.setdefault("ingest", {})
    record["ingest"].update(
        {
            "ingested_at": manifest.get("ingested_at"),
            "transcript_path": manifest["artifacts"]["transcript_path"],
            "frames_dir": manifest["artifacts"]["frames_dir"],
            "manifest_path": manifest["artifacts"]["manifest_path"],
        }
    )
    record.setdefault("video_release_date", manifest.get("video_release_date"))
    record = normalize_record_identity(record)
    record.setdefault("analysis_metadata", {})
    record["analysis_metadata"].update(
        {
            "provider": provider.provider_name,
            "model": provider.model,
            "prompt_version": config.prompt_version,
            "created_at": iso_now(),
        }
    )
    generate_pre_trade_charts(record, config)
    errors = validate_trade_record(record)
    if errors:
        raise ValueError("; ".join(errors))
    if save:
        TradeStore(config).save(record)
    return record
