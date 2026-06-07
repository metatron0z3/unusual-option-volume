from __future__ import annotations

import os
from datetime import date
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from typing import Any

os.environ.setdefault("MPLCONFIGDIR", "/private/tmp/matplotlib-codex")

import matplotlib.pyplot as plt
import mplfinance as mpf
import pandas as pd
import yfinance as yf
import urllib.request
from urllib.parse import urlencode

from .config import UovConfig


def parse_day(value: str):
    return datetime.fromisoformat(str(value).split("T")[0]).date()


def download_ohlcv(ticker: str, start, end):
    data = yf.download(
        ticker,
        start=start.isoformat(),
        end=(end + timedelta(days=1)).isoformat(),
        auto_adjust=False,
        progress=False,
        threads=False,
        interval="1d",
    )
    if getattr(data.columns, "nlevels", 1) > 1:
        data.columns = data.columns.get_level_values(0)
    data = data.dropna(how="all")
    if not data.empty:
        data.index = pd.DatetimeIndex(data.index).tz_localize(None)
    return data


def download_ohlcv_with_fallback(ticker: str, start, end):
    data = download_ohlcv(ticker, start, end)
    if not data.empty:
        return data
    symbol = f"{ticker.lower()}.us"
    url = f"https://stooq.com/q/d/l/?{urlencode({'s': symbol, 'i': 'd', 'd1': start.strftime('%Y%m%d'), 'd2': end.strftime('%Y%m%d')})}"
    with urllib.request.urlopen(url, timeout=30) as response:
        text = response.read().decode("utf-8", errors="replace")
    if not text.strip() or "No data" in text:
        return data
    stooq = pd.read_csv(StringIO(text))
    if "Date" not in stooq.columns:
        return data
    stooq["Date"] = pd.to_datetime(stooq["Date"])
    stooq = stooq.set_index("Date")
    rename_map = {column: column.capitalize() for column in stooq.columns}
    stooq = stooq.rename(columns=rename_map)
    if "Volume" not in stooq.columns:
        stooq["Volume"] = 0
    needed = ["Open", "High", "Low", "Close", "Volume"]
    if any(column not in stooq.columns for column in needed):
        return data
    stooq = stooq[needed].dropna(how="all")
    if not stooq.empty:
        stooq.index = pd.DatetimeIndex(stooq.index).tz_localize(None)
    return stooq


def limitations(data, start, end) -> list[str]:
    if data.empty:
        return [f"No OHLCV rows were available from {start} through {end}."]
    notes = []
    first = data.index.min().date()
    last = data.index.max().date()
    if first > start:
        notes.append(f"First available candle is {first}, after requested start {start}.")
    if last < end:
        notes.append(f"Last available candle is {last}, before requested end {end}.")
    return notes


def first_strike(record: dict[str, Any]):
    for trade in record.get("trades") or []:
        instrument = trade.get("instrument") or {}
        if instrument.get("strike") is not None:
            return instrument.get("strike")
    return None


def render_chart(data, output_path: Path, title: str, trade_day, strike=None) -> bool:
    if data.empty:
        return False
    kwargs: dict[str, Any] = {
        "type": "candle",
        "style": "charles",
        "volume": True,
        "title": title,
        "figsize": (14, 8),
        "returnfig": True,
        "warn_too_much_data": 10000,
    }
    trade_ts = datetime.combine(trade_day, datetime.min.time())
    if data.index.min() <= trade_ts <= data.index.max():
        kwargs["vlines"] = {"vlines": [trade_ts], "colors": ["#f59e0b"], "linestyle": ":", "linewidths": 1.6}
    if strike is not None:
        kwargs["hlines"] = {"hlines": [float(strike)], "colors": ["#dc2626"], "linestyle": "--", "linewidths": 1.0}
    fig, _axes = mpf.plot(data, **kwargs)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, bbox_inches="tight", dpi=150)
    plt.close(fig)
    return True


def render_snapshot_chart(
    data,
    output_path: Path,
    title: str,
    trade_day: date,
    expiry_day: date,
    strike: float | int | None = None,
) -> bool:
    if data.empty:
        return False
    kwargs: dict[str, Any] = {
        "type": "candle",
        "style": "charles",
        "volume": True,
        "title": title,
        "figsize": (14, 8),
        "returnfig": True,
        "warn_too_much_data": 10000,
    }
    lines = []
    for line_day in (trade_day, expiry_day):
        line_ts = datetime.combine(line_day, datetime.min.time())
        if data.index.min() <= line_ts <= data.index.max():
            lines.append(line_ts)
    if lines:
        kwargs["vlines"] = {
            "vlines": lines,
            "colors": ["#f59e0b", "#2563eb"][: len(lines)],
            "linestyle": ":",
            "linewidths": 1.6,
        }
    if strike is not None:
        kwargs["hlines"] = {"hlines": [float(strike)], "colors": ["#dc2626"], "linestyle": "--", "linewidths": 1.0}
    fig, _axes = mpf.plot(data, **kwargs)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, bbox_inches="tight", dpi=150)
    plt.close(fig)
    return True


def generate_pre_trade_charts(record: dict[str, Any], config: UovConfig | None = None) -> dict[str, Any]:
    config = config or UovConfig.load()
    ticker = record["ticker"]
    trade_key = record["trade_key"]
    trade_day = parse_day(record["primary_trade_date"])
    chart_dir = config.path("paths", "charts_dir") / trade_key
    windows = {
        "six_weeks": config.chart_windows["six_weeks_days"],
        "three_months": config.chart_windows["three_months_days"],
    }
    strike = first_strike(record)
    charts: dict[str, str | None] = {}
    chart_limitations: list[str] = []
    for label, days in windows.items():
        start = trade_day - timedelta(days=days)
        data = download_ohlcv(ticker, start, trade_day)
        path = chart_dir / f"{trade_key}-{label}.png"
        wrote = render_chart(data, path, f"{ticker} pre-trade {label.replace('_', ' ')} ({trade_key})", trade_day, strike)
        charts[label] = str(path.relative_to(config.root)) if wrote else None
        chart_limitations.extend(f"{label}: {note}" for note in limitations(data, start, trade_day))
    record.setdefault("pre_trade_analysis", {}).setdefault("charts", {}).update(charts)
    if chart_limitations:
        record["pre_trade_analysis"].setdefault("limitations", []).extend(chart_limitations)
    return {"charts": charts, "limitations": chart_limitations}


def first_expiry(record: dict[str, Any]) -> str | None:
    expiries = []
    for trade in record.get("trades") or []:
        instrument = trade.get("instrument") or {}
        expiry = instrument.get("expiration_date")
        if expiry:
            expiries.append(str(expiry).split("T")[0])
        for expiry in instrument.get("expiration_dates") or []:
            if expiry:
                expiries.append(str(expiry).split("T")[0])
    return min(expiries) if expiries else None


def _json_number(value: Any) -> float | int | None:
    if pd.isna(value):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return round(value, 6)
    number = float(value)
    return int(number) if number.is_integer() else round(number, 6)


def ohlcv_rows(data, start: date, end: date) -> list[dict[str, Any]]:
    if data.empty:
        return []
    window = data[(data.index.date >= start) & (data.index.date <= end)]
    rows = []
    column_map = {
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Adj Close": "adj_close",
        "Volume": "volume",
    }
    for index, row in window.iterrows():
        payload: dict[str, Any] = {"date": index.date().isoformat()}
        for source, target in column_map.items():
            if source in window.columns:
                payload[target] = _json_number(row[source])
        rows.append(payload)
    return rows


def trade_to_expiry_ohlcv_payload(ticker: str, data, trade_day: date, expiry_day: date) -> dict[str, Any]:
    rows = ohlcv_rows(data, trade_day, expiry_day)
    data_start = rows[0]["date"] if rows else None
    data_end = rows[-1]["date"] if rows else None
    payload_limitations = limitations(data[(data.index.date >= trade_day) & (data.index.date <= expiry_day)], trade_day, expiry_day)
    return {
        "ticker": ticker,
        "trade_date": trade_day.isoformat(),
        "expiry_date": expiry_day.isoformat(),
        "data_start": data_start,
        "data_end": data_end,
        "complete_through_expiry": bool(data_end and parse_day(data_end) >= expiry_day),
        "row_count": len(rows),
        "columns": ["date", "open", "high", "low", "close", "adj_close", "volume"],
        "rows": rows,
        "limitations": payload_limitations,
    }


def generate_price_action_snapshots(record: dict[str, Any], config: UovConfig | None = None) -> dict[str, Any]:
    config = config or UovConfig.load()
    ticker = record["ticker"]
    trade_key = record["trade_key"]
    trade_day = parse_day(record["primary_trade_date"])
    expiry_text = first_expiry(record)
    if not expiry_text:
        return {"snapshot": None, "limitations": ["No option expiration date was available on the record."]}
    expiry_day = parse_day(expiry_text)
    start = trade_day - timedelta(days=30)
    end = expiry_day + timedelta(days=10)
    data = download_ohlcv_with_fallback(ticker, start, end)
    snapshot_dir = config.path("paths", "charts_dir").parent / "price_action" / trade_key
    path = snapshot_dir / f"{trade_key}-price_action.png"
    strike = first_strike(record)
    limitations_list = limitations(data, start, end)
    wrote = render_snapshot_chart(
        data,
        path,
        f"{ticker} price action ({trade_key})",
        trade_day,
        expiry_day,
        strike=strike,
    )
    snapshot = {
        "path": str(path.relative_to(config.root)) if wrote else None,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "trade_date": trade_day.isoformat(),
        "expiry_date": expiry_day.isoformat(),
    }
    record.setdefault("price_action_snapshots", {})[trade_key] = snapshot
    ohlcv_payload = trade_to_expiry_ohlcv_payload(ticker, data, trade_day, expiry_day)
    record.setdefault("post_trade", {}).setdefault("price_action", {})["ohlcv_trade_to_expiry"] = ohlcv_payload
    record["snapshot_limitations"] = limitations_list
    return {"snapshot": snapshot, "limitations": limitations_list, "ohlcv_trade_to_expiry": ohlcv_payload}
