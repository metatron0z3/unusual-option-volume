from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any


TRADE_KEY_RE = re.compile(r"^[A-Z][A-Z0-9]{0,5}-\d{4}-\d{2}-\d{2}$")
UUID_NAMESPACE = uuid.UUID("7621a092-f842-5a0a-9c4e-8aa57a28d63a")


def canonical_trade_key(ticker: str, primary_trade_date: str) -> str:
    return f"{ticker.upper()}-{primary_trade_date}"


def stable_trade_uuid(youtube_video_id: str | None, ticker: str, primary_trade_date: str) -> str:
    basis = "|".join([youtube_video_id or "unknown-video", ticker.upper(), primary_trade_date])
    return str(uuid.uuid5(UUID_NAMESPACE, basis))


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def validate_trade_record(record: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    required = ["trade_key", "uuid", "ticker", "primary_trade_date", "video_release_date", "source_video", "ingest"]
    for name in required:
        if name not in record:
            errors.append(f"missing {name}")
    trade_key = record.get("trade_key")
    if trade_key and not TRADE_KEY_RE.match(str(trade_key)):
        errors.append("trade_key must be TICKER-YYYY-MM-DD")
    ticker = record.get("ticker")
    date = record.get("primary_trade_date")
    if ticker and date and trade_key != canonical_trade_key(str(ticker), str(date)):
        errors.append("trade_key does not match ticker and primary_trade_date")
    try:
        uuid.UUID(str(record.get("uuid")))
    except Exception:
        errors.append("uuid is not valid")
    for field in ("primary_trade_date", "video_release_date"):
        value = record.get(field)
        if value is not None:
            try:
                datetime.fromisoformat(str(value).split("T")[0])
            except ValueError:
                errors.append(f"{field} is not an ISO date")
    if "post-trade" in record:
        errors.append("post-trade analysis is out of scope for canonical UOA records")
    post_trade = record.get("post_trade")
    if post_trade is not None:
        if not isinstance(post_trade, dict):
            errors.append("post_trade must be an object")
        else:
            allowed_post_trade = {"price_action"}
            extra = set(post_trade) - allowed_post_trade
            if extra:
                errors.append(f"post_trade contains unsupported fields: {', '.join(sorted(extra))}")
            price_action = post_trade.get("price_action")
            if price_action is not None:
                if not isinstance(price_action, dict):
                    errors.append("post_trade.price_action must be an object")
                else:
                    allowed_price_action = {"ohlcv_trade_to_expiry"}
                    extra = set(price_action) - allowed_price_action
                    if extra:
                        errors.append(
                            f"post_trade.price_action contains unsupported fields: {', '.join(sorted(extra))}"
                        )
                    ohlcv = price_action.get("ohlcv_trade_to_expiry")
                    if ohlcv is not None:
                        if not isinstance(ohlcv, dict):
                            errors.append("post_trade.price_action.ohlcv_trade_to_expiry must be an object")
                        else:
                            allowed_ohlcv = {
                                "columns",
                                "complete_through_expiry",
                                "data_end",
                                "data_start",
                                "expiry_date",
                                "limitations",
                                "rows",
                                "row_count",
                                "ticker",
                                "trade_date",
                            }
                            extra = set(ohlcv) - allowed_ohlcv
                            if extra:
                                errors.append(
                                    "post_trade.price_action.ohlcv_trade_to_expiry contains unsupported fields: "
                                    + ", ".join(sorted(extra))
                                )
                            if not isinstance(ohlcv.get("rows", []), list):
                                errors.append("post_trade.price_action.ohlcv_trade_to_expiry.rows must be a list")
    return errors


def normalize_record_identity(record: dict[str, Any]) -> dict[str, Any]:
    ticker = str(record["ticker"]).upper()
    trade_date = str(record["primary_trade_date"]).split("T")[0]
    source_video = record.setdefault("source_video", {})
    record["ticker"] = ticker
    record["primary_trade_date"] = trade_date
    record["trade_key"] = canonical_trade_key(ticker, trade_date)
    record["uuid"] = stable_trade_uuid(source_video.get("youtube_video_id"), ticker, trade_date)
    return record
