from uov_mcp.migration import iso_from_legacy_key
from uov_mcp.schema import canonical_trade_key, stable_trade_uuid, validate_trade_record


def test_stable_uuid_is_deterministic():
    first = stable_trade_uuid("abc123", "tsla", "2026-01-06")
    second = stable_trade_uuid("abc123", "TSLA", "2026-01-06")
    assert first == second


def test_canonical_key_uses_iso_date():
    assert canonical_trade_key("tsla", "2026-01-06") == "TSLA-2026-01-06"


def test_legacy_key_date_conversion():
    assert iso_from_legacy_key("AI-01-06-25") == ("AI", "2025-06-01")


def test_validation_rejects_legacy_hyphenated_post_trade():
    record = {
        "trade_key": "TSLA-2026-01-06",
        "uuid": stable_trade_uuid("v", "TSLA", "2026-01-06"),
        "ticker": "TSLA",
        "primary_trade_date": "2026-01-06",
        "video_release_date": "2026-01-07",
        "source_video": {},
        "ingest": {},
        "post-trade": {},
    }
    assert "post-trade analysis is out of scope for canonical UOA records" in validate_trade_record(record)


def test_validation_allows_ohlcv_only_post_trade():
    record = {
        "trade_key": "TSLA-2026-01-06",
        "uuid": stable_trade_uuid("v", "TSLA", "2026-01-06"),
        "ticker": "TSLA",
        "primary_trade_date": "2026-01-06",
        "video_release_date": "2026-01-07",
        "source_video": {},
        "ingest": {},
        "post_trade": {
            "price_action": {
                "ohlcv_trade_to_expiry": {
                    "ticker": "TSLA",
                    "trade_date": "2026-01-06",
                    "expiry_date": "2026-02-20",
                    "data_start": "2026-01-06",
                    "data_end": "2026-02-20",
                    "complete_through_expiry": True,
                    "row_count": 1,
                    "columns": ["date", "open", "high", "low", "close", "volume"],
                    "rows": [{"date": "2026-01-06", "open": 1, "high": 2, "low": 1, "close": 2, "volume": 100}],
                    "limitations": [],
                }
            }
        },
    }
    assert validate_trade_record(record) == []


def test_validation_rejects_unsupported_post_trade_fields():
    record = {
        "trade_key": "TSLA-2026-01-06",
        "uuid": stable_trade_uuid("v", "TSLA", "2026-01-06"),
        "ticker": "TSLA",
        "primary_trade_date": "2026-01-06",
        "video_release_date": "2026-01-07",
        "source_video": {},
        "ingest": {},
        "post_trade": {"analysis": "not allowed"},
    }
    assert "post_trade contains unsupported fields: analysis" in validate_trade_record(record)
