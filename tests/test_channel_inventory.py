from datetime import date, timedelta

import pytest

from uov_mcp.channel_inventory import (
    ChannelVideo,
    classify_video,
    merge_api_and_ytdlp_videos,
    queued_inventory_entries,
    trade_related_title_score,
)
from uov_mcp.config import UovConfig, load_project_env, yt_dlp_auth_options


def test_trade_related_title_with_ticker_is_high_confidence():
    related, confidence, _reason = trade_related_title_score("$11 Million Trade in Tesla Stock (TSLA): Buy?")
    assert related is True
    assert confidence == "high"


def test_promotional_title_is_not_trade_related():
    related, _confidence, reason = trade_related_title_score("107% Portfolio Return in 2025: How We Beat the Market")
    assert related is False
    assert "promotional" in reason


def test_classify_existing_canonical_by_video_id():
    video = ChannelVideo("abc", "https://www.youtube.com/watch?v=abc", "Any title", "2026-01-01")
    result = classify_video(
        video,
        by_video_id={"abc": {"trade_key": "TSLA-2026-01-01"}},
        by_title={},
        quarantine_by_title={},
        older_than=date.today() - timedelta(days=400),
    )
    assert result["ingest_status"] == "already_ingested_and_analyzed"


def test_classify_older_public_trade_video():
    video = ChannelVideo(
        "abc",
        "https://www.youtube.com/watch?v=abc",
        "$11 Million Trade in Tesla Stock (TSLA): Buy?",
        "2020-01-01",
        availability="public",
    )
    result = classify_video(video, by_video_id={}, by_title={}, quarantine_by_title={}, older_than=date.today())
    assert result["ingest_status"] == "older_uningested_public_trade"


def test_queue_prioritizes_older_uningested_trades():
    inventory = {
        "entries": [
            {"youtube_video_id": "new-1", "published_at": "2026-02-01", "ingest_status": "needs_ingest"},
            {"youtube_video_id": "old-2", "published_at": "2024-02-01", "ingest_status": "older_uningested_public_trade"},
            {"youtube_video_id": "old-1", "published_at": "2023-01-01", "ingest_status": "older_uningested_public_trade"},
        ]
    }

    queue = queued_inventory_entries(inventory, include_older=True)

    assert [item["youtube_video_id"] for item in queue] == ["old-1", "old-2", "new-1"]


def test_merge_api_inventory_overlays_ytdlp_availability():
    api_video = ChannelVideo(
        "abc",
        "https://www.youtube.com/watch?v=abc",
        "API title",
        "2026-01-01",
        channel_id="channel",
        channel_name="Channel",
        availability="public",
    )
    ytdlp_video = ChannelVideo(
        "abc",
        "https://www.youtube.com/watch?v=abc",
        "yt-dlp title",
        None,
        availability="subscriber_only",
    )

    merged = merge_api_and_ytdlp_videos([api_video], [ytdlp_video])

    assert len(merged) == 1
    assert merged[0].title == "yt-dlp title"
    assert merged[0].published_at == "2026-01-01"
    assert merged[0].availability == "subscriber_only"


def test_project_env_loader_sets_missing_values(tmp_path, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    (tmp_path / ".env").write_text("YOUTUBE_API_KEY=test-key\n")

    load_project_env(tmp_path)

    assert "YOUTUBE_API_KEY" in __import__("os").environ


def test_sync_execute_requires_openai_credentials(monkeypatch, tmp_path):
    from uov_mcp.channel_inventory import ingest_channel_inventory_queue

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_ADMIN_KEY", raising=False)
    config = UovConfig(
        {
            "analysis": {"provider": "openai", "model": "test", "prompt_version": "test"},
            "paths": {},
            "frames": {"interval_seconds": 30},
            "charts": {"windows": {}},
        },
        root=tmp_path,
    )

    with pytest.raises(ValueError, match="requires OPENAI_API_KEY"):
        ingest_channel_inventory_queue(config=config, execute=True)


def test_yt_dlp_auth_options_use_env_cookie_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("YTDLP_COOKIES_FROM_BROWSER", "chrome")
    monkeypatch.setenv("YTDLP_COOKIEFILE", "cookies.txt")
    config = UovConfig({"youtube": {}}, root=tmp_path)

    opts = yt_dlp_auth_options(config)

    assert opts["cookiesfrombrowser"] == ("chrome",)
    assert opts["cookiefile"] == str(tmp_path / "cookies.txt")


def test_existing_indexes_include_related_source_videos(tmp_path):
    from uov_mcp.channel_inventory import existing_indexes

    records_dir = tmp_path / "results" / "trades"
    quarantine_dir = tmp_path / "results" / "quarantine"
    records_dir.mkdir(parents=True)
    quarantine_dir.mkdir(parents=True)
    (records_dir / "BTDR-2026-06-04.json").write_text(
        """{
          "trade_key": "BTDR-2026-06-04",
          "uuid": "a9163232-9e2c-50ae-a962-fa9554ae6206",
          "ticker": "BTDR",
          "primary_trade_date": "2026-06-04",
          "video_release_date": "2026-06-05",
          "source_video": {"youtube_video_id": "primary", "video_title": "Primary title"},
          "related_source_videos": [{"youtube_video_id": "related", "video_title": "Related title"}],
          "ingest": {}
        }"""
    )
    config = UovConfig(
        {
            "paths": {"records_dir": str(records_dir), "quarantine_dir": str(quarantine_dir)},
            "analysis": {"provider": "openai", "model": "test", "prompt_version": "test"},
            "frames": {"interval_seconds": 30},
            "charts": {"windows": {}},
        },
        root=tmp_path,
    )

    by_video_id, by_title, _quarantine = existing_indexes(config)

    assert by_video_id["related"]["trade_key"] == "BTDR-2026-06-04"
    assert by_title["relatedtitle"]["trade_key"] == "BTDR-2026-06-04"


def test_existing_indexes_pick_up_manual_quarantine_titles(tmp_path):
    from uov_mcp.channel_inventory import existing_indexes

    records_dir = tmp_path / "results" / "trades"
    quarantine_dir = tmp_path / "results" / "quarantine" / "low_confidence"
    records_dir.mkdir(parents=True)
    quarantine_dir.mkdir(parents=True)
    (quarantine_dir / "NFLX-hSRboJRkWHw.json").write_text(
        """{
          "video_id": "hSRboJRkWHw",
          "youtube_url": "https://www.youtube.com/watch?v=hSRboJRkWHw",
          "video_title": "$35 Million Trade in Netflix (NFLX): Buy into Earnings?",
          "source_video": {"youtube_video_id": "hSRboJRkWHw", "video_title": "$35 Million Trade in Netflix (NFLX): Buy into Earnings?"},
          "reason": "low confidence"
        }"""
    )
    config = UovConfig(
        {
            "paths": {"records_dir": str(records_dir), "quarantine_dir": str(tmp_path / "results" / "quarantine")},
            "analysis": {"provider": "openai", "model": "test", "prompt_version": "test"},
            "frames": {"interval_seconds": 30},
            "charts": {"windows": {}},
        },
        root=tmp_path,
    )

    _by_video_id, by_title, quarantine_by_title = existing_indexes(config)

    assert "35milliontradeinnetflixnflxbuyintoearnings" in quarantine_by_title
