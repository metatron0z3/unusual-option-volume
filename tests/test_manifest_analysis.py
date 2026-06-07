from pathlib import Path

import pandas as pd

from uov_mcp.analysis import extract_trade_record
from uov_mcp.charts import first_expiry, generate_price_action_snapshots
from uov_mcp.config import UovConfig
from uov_mcp.ingest import manifest_from_info, youtube_url_kind
from uov_mcp.jsonio import write_json


def test_youtube_url_kind():
    assert youtube_url_kind("https://www.youtube.com/watch?v=abc") == "video"
    assert youtube_url_kind("https://www.youtube.com/playlist?list=xyz") == "playlist"
    assert youtube_url_kind("https://www.youtube.com/@channel") == "channel"


def test_manifest_extraction_with_fake_provider(tmp_path, monkeypatch):
    raw = {
        "paths": {
            "input_dir": "input",
            "audio_dir": "audio",
            "ingest_dir": "ingest",
            "records_dir": "records",
            "charts_dir": "charts",
            "quarantine_dir": "quarantine",
            "prompt_dir": "prompts",
        },
        "youtube": {},
        "frames": {"interval_seconds": 5},
        "transcription": {"provider": "none", "model": "none", "device": "cpu", "compute_type": "int8"},
        "analysis": {"provider": "fake", "model": "fake-model", "prompt_version": "test-v1"},
        "charts": {"windows": {"six_weeks_days": 42, "three_months_days": 92}},
    }
    config = UovConfig(raw, root=tmp_path)
    run_dir = tmp_path / "ingest" / "vid123"
    run_dir.mkdir(parents=True)
    info = {
        "id": "vid123",
        "webpage_url": "https://www.youtube.com/watch?v=vid123",
        "channel_id": "chan123",
        "channel": "UOA Channel",
        "title": "TSLA unusual options",
        "upload_date": "20260107",
    }
    manifest = manifest_from_info(info, info["webpage_url"], run_dir, config)
    manifest_path = write_json(run_dir / "run_manifest.json", manifest)
    write_json(run_dir / "transcript.json", [{"start": 1.0, "end": 2.0, "text": "TSLA calls on January 6"}])
    (run_dir / "frames").mkdir()

    class FakeProvider:
        provider_name = "fake"
        model = "fake-model"

        def extract_trade_record(self, manifest, transcript, frames):
            return {
                "ticker": "TSLA",
                "underlying": "Tesla",
                "primary_trade_date": "2026-01-06",
                "trades": [],
                "pre_trade_analysis": {
                    "summary": "Fixture transcript discusses TSLA unusual call activity.",
                    "trade_type": ["bullish", "opening"],
                    "directional_prediction": None,
                    "prior_position_context": None,
                    "confidence": "medium",
                    "evidence": [{"source": "transcript", "time_range_seconds": [1.0, 2.0], "note": "fixture"}],
                },
            }

    def fake_charts(record, config):
        record["pre_trade_analysis"]["charts"] = {"six_weeks": None, "three_months": None}
        return {"charts": record["pre_trade_analysis"]["charts"], "limitations": ["mocked"]}

    monkeypatch.setattr("uov_mcp.analysis.provider_for", lambda _config: FakeProvider())
    monkeypatch.setattr("uov_mcp.analysis.generate_pre_trade_charts", fake_charts)

    record = extract_trade_record(Path(manifest_path), config=config)

    assert record["trade_key"] == "TSLA-2026-01-06"
    assert record["source_video"]["youtube_video_id"] == "vid123"
    assert record["video_release_date"] == "2026-01-07"
    assert (tmp_path / "records" / "TSLA-2026-01-06.json").exists()


def test_price_action_snapshot_uses_trade_and_expiry_dates(tmp_path, monkeypatch):
    config = UovConfig(
        {
            "paths": {
                "input_dir": "input",
                "audio_dir": "audio",
                "ingest_dir": "ingest",
                "records_dir": "records",
                "charts_dir": "charts",
                "quarantine_dir": "quarantine",
                "prompt_dir": "prompts",
            },
            "youtube": {},
            "frames": {"interval_seconds": 5},
            "transcription": {"provider": "none", "model": "none", "device": "cpu", "compute_type": "int8"},
            "analysis": {"provider": "fake", "model": "fake-model", "prompt_version": "test-v1"},
            "charts": {"windows": {"six_weeks_days": 42, "three_months_days": 92}},
        },
        root=tmp_path,
    )
    record = {
        "trade_key": "TSLA-2026-01-06",
        "uuid": "11111111-1111-4111-8111-111111111111",
        "ticker": "TSLA",
        "underlying": "Tesla",
        "primary_trade_date": "2026-01-06",
        "video_release_date": "2026-01-07",
        "source_video": {"youtube_video_id": "vid123"},
        "ingest": {},
        "trades": [{"instrument": {"expiration_date": "2026-02-20", "strike": 250, "type": "call"}}],
    }
    monkeypatch.setattr(
        "uov_mcp.charts.download_ohlcv_with_fallback",
        lambda *_args, **_kwargs: pd.DataFrame(
            {
                "Open": [1.0],
                "High": [2.0],
                "Low": [0.5],
                "Close": [1.5],
                "Volume": [1000],
            },
            index=pd.to_datetime(["2026-01-01"]),
        ),
    )
    monkeypatch.setattr("uov_mcp.charts.render_snapshot_chart", lambda *args, **kwargs: True)

    result = generate_price_action_snapshots(record, config=config)

    assert first_expiry(record) == "2026-02-20"
    assert record["price_action_snapshots"]["TSLA-2026-01-06"]["trade_date"] == "2026-01-06"
    assert result["snapshot"]["expiry_date"] == "2026-02-20"
    ohlcv = record["post_trade"]["price_action"]["ohlcv_trade_to_expiry"]
    assert ohlcv["trade_date"] == "2026-01-06"
    assert ohlcv["expiry_date"] == "2026-02-20"
    assert ohlcv["row_count"] == 0
