from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import yt_dlp

from .analysis import extract_trade_record
from .charts import generate_pre_trade_charts
from .config import UovConfig, yt_dlp_auth_options
from .ingest import ingest_youtube_url
from .jsonio import read_json, write_json
from .store import TradeStore


INVENTORY_PATH = Path("results/channel_inventory.json")


@dataclass
class ChannelVideo:
    youtube_video_id: str
    youtube_url: str
    title: str
    published_at: str | None
    channel_id: str | None = None
    channel_name: str | None = None
    availability: str = "unknown"


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalized_title(value: str) -> str:
    value = re.sub(r"-\d{2}-\d{2}-\d{2,4}$", "", value)
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def video_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def iso_from_yt_date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    if re.match(r"^\d{8}$", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    if "T" in text:
        return text.split("T", 1)[0]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", text):
        return text
    return None


def enumerate_channel_with_youtube_api(channel_id: str, api_key: str) -> list[ChannelVideo]:
    base = "https://www.googleapis.com/youtube/v3"

    def get_json(path: str, params: dict[str, Any]) -> dict[str, Any]:
        params = {**params, "key": api_key}
        url = f"{base}/{path}?{urllib.parse.urlencode(params)}"
        with urllib.request.urlopen(url, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    channel = get_json("channels", {"part": "contentDetails,snippet", "id": channel_id})
    items = channel.get("items") or []
    if not items:
        raise ValueError(f"Channel not found: {channel_id}")
    uploads_playlist_id = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    channel_name = items[0].get("snippet", {}).get("title")

    videos: list[ChannelVideo] = []
    page_token = None
    while True:
        params = {
            "part": "snippet,status",
            "playlistId": uploads_playlist_id,
            "maxResults": 50,
        }
        if page_token:
            params["pageToken"] = page_token
        page = get_json("playlistItems", params)
        for item in page.get("items") or []:
            snippet = item.get("snippet") or {}
            status = item.get("status") or {}
            resource = snippet.get("resourceId") or {}
            video_id = resource.get("videoId")
            if not video_id:
                continue
            videos.append(
                ChannelVideo(
                    youtube_video_id=video_id,
                    youtube_url=video_url(video_id),
                    title=snippet.get("title") or "",
                    published_at=iso_from_yt_date(snippet.get("publishedAt")),
                    channel_id=channel_id,
                    channel_name=channel_name,
                    availability="private" if status.get("privacyStatus") == "private" else "public",
                )
            )
        page_token = page.get("nextPageToken")
        if not page_token:
            break
    return videos


def enumerate_channel_with_ytdlp(channel_url: str, config: UovConfig | None = None) -> list[ChannelVideo]:
    url = channel_url.rstrip("/") + "/videos"
    opts = {
        "quiet": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True,
        "no_warnings": True,
    }
    if config:
        opts.update(yt_dlp_auth_options(config))
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    channel_id = info.get("channel_id") or info.get("id")
    channel_name = info.get("channel") or info.get("uploader") or info.get("title")
    videos = []
    for entry in info.get("entries") or []:
        if not entry:
            continue
        video_id = entry.get("id")
        if not video_id:
            continue
        availability = entry.get("availability") or "unknown"
        if entry.get("is_private"):
            availability = "private"
        videos.append(
            ChannelVideo(
                youtube_video_id=video_id,
                youtube_url=video_url(video_id),
                title=entry.get("title") or "",
                published_at=iso_from_yt_date(entry.get("upload_date") or entry.get("timestamp")),
                channel_id=entry.get("channel_id") or channel_id,
                channel_name=entry.get("channel") or channel_name,
                availability=availability,
            )
        )
    return videos


def merge_api_and_ytdlp_videos(api_videos: list[ChannelVideo], ytdlp_videos: list[ChannelVideo]) -> list[ChannelVideo]:
    """Use API inventory as the base and overlay yt-dlp availability/title evidence."""
    ytdlp_by_id = {video.youtube_video_id: video for video in ytdlp_videos}
    merged: list[ChannelVideo] = []
    seen = set()

    for api_video in api_videos:
        seen.add(api_video.youtube_video_id)
        ytdlp_video = ytdlp_by_id.get(api_video.youtube_video_id)
        if not ytdlp_video:
            merged.append(api_video)
            continue
        availability = ytdlp_video.availability or api_video.availability
        if api_video.availability == "private":
            availability = "private"
        merged.append(
            ChannelVideo(
                youtube_video_id=api_video.youtube_video_id,
                youtube_url=api_video.youtube_url,
                title=ytdlp_video.title or api_video.title,
                published_at=api_video.published_at or ytdlp_video.published_at,
                channel_id=api_video.channel_id or ytdlp_video.channel_id,
                channel_name=api_video.channel_name or ytdlp_video.channel_name,
                availability=availability,
            )
        )

    for video in ytdlp_videos:
        if video.youtube_video_id not in seen:
            merged.append(video)

    return merged


def existing_indexes(config: UovConfig) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, list[str]]]:
    by_video_id: dict[str, dict[str, Any]] = {}
    by_title: dict[str, dict[str, Any]] = {}
    store = TradeStore(config)
    for key in store.list_keys():
        record = store.get(key)
        source = record.get("source_video") or {}
        if source.get("youtube_video_id"):
            by_video_id[str(source["youtube_video_id"])] = record
        title = source.get("video_title")
        if title:
            by_title[normalized_title(str(title))] = record
        for related in record.get("related_source_videos") or []:
            if related.get("youtube_video_id"):
                by_video_id[str(related["youtube_video_id"])] = record
            related_title = related.get("video_title")
            if related_title:
                by_title[normalized_title(str(related_title))] = record

    coverage_path = config.root / "results" / "video_analysis_coverage.json"
    if coverage_path.exists():
        try:
            coverage = read_json(coverage_path)
        except Exception:
            coverage = {}
        for item in coverage.get("unique_videos", []):
            match = item.get("match") or {}
            paths = match.get("canonical_record_paths") or []
            if not paths:
                continue
            try:
                record = read_json(config.root / paths[0])
            except Exception:
                continue
            title = item.get("video_title_from_filename")
            if title:
                by_title.setdefault(normalized_title(str(title)), record)

    quarantine_by_title: dict[str, list[str]] = {}
    for path in config.path("paths", "quarantine_dir").glob("**/*.json"):
        if path.name == "review_manifest.json":
            continue
        try:
            payload = read_json(path)
        except Exception:
            continue
        title = None
        if payload.get("coverage_item"):
            title = payload["coverage_item"].get("video_title_from_filename")
        if not title and payload.get("record"):
            title = (payload["record"].get("source_video") or {}).get("video_title")
        if not title and payload.get("candidates"):
            title = ((payload["candidates"][0].get("source_video") or {}).get("video_title"))
        if not title and payload.get("video_title"):
            title = payload.get("video_title")
        if not title and payload.get("source_video"):
            title = (payload["source_video"] or {}).get("video_title")
        if title:
            quarantine_by_title.setdefault(normalized_title(str(title)), []).append(str(path.relative_to(config.root)))
    return by_video_id, by_title, quarantine_by_title


def trade_related_title_score(title: str) -> tuple[bool, str, str]:
    text = title.lower()
    strong_patterns = [
        r"\$\s?\d",
        r"\btrade\b",
        r"\boptions?\b",
        r"\bstock\b",
        r"\bbuy\b",
        r"\bsell\b",
        r"\bearnings?\b",
        r"\bleap\b",
    ]
    promo_patterns = [
        r"\bportfolio return\b",
        r"\bperformance explained\b",
        r"\bhow we beat\b",
        r"\bhow we manage risk\b",
        r"\bsmart money trades options\b",
    ]
    ticker_hint = bool(re.search(r"\([A-Z][A-Z0-9]{0,5}\)", title)) or bool(re.search(r"\b[A-Z]{2,5} stock\b", title))
    strong_hits = sum(1 for pattern in strong_patterns if re.search(pattern, text))
    if ticker_hint and strong_hits >= 1:
        return True, "high", "title includes ticker/company and trade-related language"
    if strong_hits >= 3 and not any(re.search(pattern, text) for pattern in promo_patterns):
        return True, "medium", "title has multiple trade-related signals"
    if any(re.search(pattern, text) for pattern in promo_patterns):
        return False, "medium", "title appears promotional/educational rather than a specific trade"
    return False, "low", "title lacks enough specific trade signals"


def classify_video(
    video: ChannelVideo,
    *,
    by_video_id: dict[str, dict[str, Any]],
    by_title: dict[str, dict[str, Any]],
    quarantine_by_title: dict[str, list[str]],
    older_than: date,
) -> dict[str, Any]:
    title_key = normalized_title(video.title)
    canonical = by_video_id.get(video.youtube_video_id) or by_title.get(title_key)
    if canonical:
        return {
            "ingest_status": "already_ingested_and_analyzed",
            "trade_related": True,
            "trade_related_confidence": "high",
            "canonical_trade_key": canonical.get("trade_key"),
            "record_path": str(TradeStore().record_path(canonical["trade_key"]).relative_to(UovConfig.load().root)),
            "reason": "matched existing canonical record by YouTube ID or normalized title",
        }
    if title_key in quarantine_by_title:
        return {
            "ingest_status": "already_ingested_needs_review",
            "trade_related": True,
            "trade_related_confidence": "medium",
            "canonical_trade_key": None,
            "record_path": None,
            "quarantine_paths": quarantine_by_title[title_key],
            "reason": "matched existing quarantine item by normalized title",
        }
    if video.availability in {"private", "premium_only", "subscriber_only"}:
        return {
            "ingest_status": "members_only_or_private",
            "trade_related": None,
            "trade_related_confidence": "unknown",
            "canonical_trade_key": None,
            "record_path": None,
            "reason": f"video availability is {video.availability}",
        }
    trade_related, confidence, reason = trade_related_title_score(video.title)
    if not trade_related:
        return {
            "ingest_status": "not_trade_related",
            "trade_related": False,
            "trade_related_confidence": confidence,
            "canonical_trade_key": None,
            "record_path": None,
            "reason": reason,
        }
    published = date.fromisoformat(video.published_at) if video.published_at else None
    status = "older_uningested_public_trade" if published and published < older_than else "needs_ingest"
    return {
        "ingest_status": status,
        "trade_related": True,
        "trade_related_confidence": confidence,
        "canonical_trade_key": None,
        "record_path": None,
        "reason": reason,
    }


def queued_inventory_entries(inventory: dict[str, Any], include_older: bool = True) -> list[dict[str, Any]]:
    statuses = {"needs_ingest"}
    if include_older:
        statuses.add("older_uningested_public_trade")
    queue = [entry for entry in inventory.get("entries", []) if entry.get("ingest_status") in statuses]
    status_rank = {
        "older_uningested_public_trade": 0,
        "needs_ingest": 1,
    }
    queue.sort(
        key=lambda entry: (
            status_rank.get(str(entry.get("ingest_status")), 99),
            str(entry.get("published_at") or "9999-12-31"),
            str(entry.get("youtube_video_id") or ""),
        )
    )
    return queue


def enumerate_channel(config: UovConfig, source: str = "auto") -> list[ChannelVideo]:
    youtube = config.raw.get("youtube", {})
    api_key = os.environ.get("YOUTUBE_API_KEY")
    channel_id = youtube.get("channel_id")
    channel_url = youtube.get("channel_url")
    if source == "auto" and api_key and channel_id and channel_url:
        api_videos = enumerate_channel_with_youtube_api(channel_id, api_key)
        ytdlp_videos = enumerate_channel_with_ytdlp(channel_url, config)
        return merge_api_and_ytdlp_videos(api_videos, ytdlp_videos)
    if source in {"auto", "youtube_api"} and api_key and channel_id:
        return enumerate_channel_with_youtube_api(channel_id, api_key)
    if source == "youtube_api":
        raise ValueError("youtube_api source requires YOUTUBE_API_KEY and youtube.channel_id")
    if not channel_url:
        raise ValueError("youtube.channel_url is not configured")
    return enumerate_channel_with_ytdlp(channel_url, config)


def build_channel_inventory(
    *,
    config: UovConfig | None = None,
    source: str = "auto",
    older_than_days: int = 365,
) -> dict[str, Any]:
    config = config or UovConfig.load()
    videos = enumerate_channel(config, source)
    by_video_id, by_title, quarantine_by_title = existing_indexes(config)
    older_than = datetime.now(UTC).date() - timedelta(days=older_than_days)
    entries = []
    for video in videos:
        classification = classify_video(
            video,
            by_video_id=by_video_id,
            by_title=by_title,
            quarantine_by_title=quarantine_by_title,
            older_than=older_than,
        )
        entries.append(
            {
                "youtube_video_id": video.youtube_video_id,
                "youtube_url": video.youtube_url,
                "title": video.title,
                "published_at": video.published_at,
                "channel_id": video.channel_id,
                "channel_name": video.channel_name,
                "availability": video.availability,
                **classification,
            }
        )
    status_counts: dict[str, int] = {}
    for entry in entries:
        status_counts[entry["ingest_status"]] = status_counts.get(entry["ingest_status"], 0) + 1
    payload = {
        "generated_at": iso_now(),
        "source": source,
        "channel_id": config.raw.get("youtube", {}).get("channel_id"),
        "channel_url": config.raw.get("youtube", {}).get("channel_url"),
        "older_than_days": older_than_days,
        "video_count": len(entries),
        "status_counts": status_counts,
        "entries": entries,
    }
    write_json(config.root / INVENTORY_PATH, payload)
    return payload


def ingest_channel_inventory_queue(
    *,
    config: UovConfig | None = None,
    inventory_path: Path | None = None,
    limit: int | None = None,
    include_older: bool = True,
    execute: bool = False,
) -> dict[str, Any]:
    config = config or UovConfig.load()
    if execute and config.analysis_provider == "openai" and not (
        os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENAI_ADMIN_KEY")
    ):
        raise ValueError("sync-channel --execute requires OPENAI_API_KEY or OPENAI_ADMIN_KEY for the OpenAI analyzer")
    inventory_path = inventory_path or config.root / INVENTORY_PATH
    inventory_path = inventory_path if inventory_path.is_absolute() else config.root / inventory_path
    inventory = read_json(inventory_path)
    queue = queued_inventory_entries(inventory, include_older=include_older)
    if limit is not None:
        queue = queue[:limit]
    results = []
    for entry in queue:
        item = {
            "youtube_video_id": entry["youtube_video_id"],
            "youtube_url": entry["youtube_url"],
            "title": entry["title"],
            "executed": execute,
            "manifests": [],
            "records": [],
            "errors": [],
        }
        if execute:
            try:
                manifests = ingest_youtube_url(entry["youtube_url"], config=config)
                item["manifests"] = manifests
                for manifest in manifests:
                    manifest_path = config.root / manifest["artifacts"]["manifest_path"]
                    record = extract_trade_record(manifest_path, config=config)
                    generate_pre_trade_charts(record, config)
                    item["records"].append({"trade_key": record["trade_key"], "uuid": record["uuid"]})
            except Exception as error:
                item["errors"].append(str(error))
        results.append(item)
    payload = {
        "generated_at": iso_now(),
        "inventory_path": str(inventory_path.relative_to(config.root)),
        "execute": execute,
        "queued_count": len(queue),
        "results": results,
    }
    write_json(config.root / "results" / "channel_ingest_queue.json", payload)
    return payload


def analyze_channel_ingest_queue(
    *,
    config: UovConfig | None = None,
    queue_path: Path | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    config = config or UovConfig.load()
    if config.analysis_provider == "openai" and not (
        os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENAI_ADMIN_KEY")
    ):
        raise ValueError("analyze-channel-queue requires OPENAI_API_KEY or OPENAI_ADMIN_KEY for the OpenAI analyzer")
    queue_path = queue_path or config.root / "results" / "channel_ingest_queue.json"
    queue_path = queue_path if queue_path.is_absolute() else config.root / queue_path
    queue = read_json(queue_path)
    items = queue.get("results", [])
    if limit is not None:
        items = items[:limit]
    for item in items:
        item["records"] = []
        item["errors"] = []
        for manifest in item.get("manifests") or []:
            manifest_path = config.root / manifest["artifacts"]["manifest_path"]
            try:
                record = extract_trade_record(manifest_path, config=config)
                generate_pre_trade_charts(record, config)
                item["records"].append({"trade_key": record["trade_key"], "uuid": record["uuid"]})
            except Exception as error:
                item["errors"].append(str(error))
    write_json(queue_path, queue)
    return {
        "generated_at": iso_now(),
        "queue_path": str(queue_path.relative_to(config.root)),
        "processed_count": len(items),
        "record_count": sum(len(item.get("records") or []) for item in items),
        "error_count": sum(1 for item in items if item.get("errors")),
    }
