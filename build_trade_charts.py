import argparse
import difflib
import html
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/private/tmp/matplotlib-codex")

import matplotlib.pyplot as plt
import mplfinance as mpf
import pandas as pd
import yfinance as yf


ROOT = Path(__file__).parent
RESULTS_DIR = ROOT / "results"
DEFAULT_INPUT = RESULTS_DIR / "analyzed-combined.json"
CHARTS_DIR = RESULTS_DIR / "charts"
HTML_DIR = RESULTS_DIR / "html"


def safe_name(value):
    return re.sub(r"[/\x00]+", "_", str(value)).strip() or "unnamed"


def parse_day(value):
    if not value:
        return None
    return datetime.fromisoformat(str(value).split("T")[0]).date()


def fmt(value, fallback="unknown"):
    if value is None or value == "":
        return fallback
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def fmt_money(value):
    if value is None:
        return "unknown"
    return f"${float(value):,.2f}"


def fmt_percent(value):
    if value is None:
        return "unknown"
    return f"{float(value):,.2f}%"


def load_trade(input_path, trade_key):
    try:
        payload = json.loads(input_path.read_text())
    except FileNotFoundError:
        raise SystemExit(f"Input file not found: {input_path}")
    except json.JSONDecodeError as error:
        raise SystemExit(f"Input file is not valid JSON: {input_path}: {error}")

    if trade_key in payload:
        return trade_key, payload[trade_key], payload

    close = difflib.get_close_matches(trade_key, payload.keys(), n=8, cutoff=0.35)
    suggestion_text = "\n".join(f"  - {item}" for item in close) if close else "  (no close matches)"
    raise SystemExit(f"Trade key not found: {trade_key}\nClose matches:\n{suggestion_text}")


def select_trade(record):
    post_trade = record.get("post-trade", {})
    measured = post_trade.get("measured_trade")
    if isinstance(measured, dict):
        return measured

    trades = record.get("pre-trade", {}).get("trades") or []
    for role in ("rolled_to_trade", "primary_open_trade"):
        for trade in trades:
            if trade.get("role") == role:
                return trade
    return trades[0] if trades else {}


def trade_instrument(trade):
    return trade.get("instrument") or {}


def expiry_date(record, selected_trade):
    expiry = parse_day(trade_instrument(selected_trade).get("expiration_date"))
    if expiry:
        return expiry
    for trade in record.get("pre-trade", {}).get("trades") or []:
        expiry = parse_day(trade_instrument(trade).get("expiration_date"))
        if expiry:
            return expiry
    return None


def price_value(trade, *names):
    for name in names:
        if trade.get(name) is not None:
            return trade.get(name)
    return None


def download_prices(ticker, start, end):
    fetch_end = end + timedelta(days=1)
    data = yf.download(
        ticker,
        start=start.isoformat(),
        end=fetch_end.isoformat(),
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


def chart_limitations(data, start, end):
    if data.empty:
        return [f"No OHLCV rows were available from {start} through {end}."]
    limitations = []
    first = data.index.min().date()
    last = data.index.max().date()
    if first > start:
        limitations.append(f"First available candle is {first}, after requested start {start}.")
    if last < end:
        limitations.append(f"Last available candle is {last}, before requested end {end}.")
    return limitations


def render_chart(data, output_path, title, trade_day, expiry_day=None, strike=None):
    if data.empty:
        return False

    kwargs = {
        "type": "candle",
        "style": "charles",
        "volume": True,
        "title": title,
        "figsize": (14, 8),
        "returnfig": True,
        "warn_too_much_data": 10000,
    }

    vlines = []
    colors = []
    if trade_day:
        trade_ts = datetime.combine(trade_day, datetime.min.time())
        if data.index.min() <= trade_ts <= data.index.max():
            vlines.append(trade_ts)
            colors.append("#f59e0b")
    if expiry_day:
        expiry_ts = datetime.combine(expiry_day, datetime.min.time())
        if data.index.min() <= expiry_ts <= data.index.max():
            vlines.append(expiry_ts)
            colors.append("#2563eb")
    if vlines:
        kwargs["vlines"] = {
            "vlines": vlines,
            "colors": colors,
            "linestyle": ":",
            "linewidths": 1.6,
            "alpha": 0.9,
        }

    if strike is not None:
        kwargs["hlines"] = {
            "hlines": [float(strike)],
            "colors": ["#dc2626"],
            "linestyle": "--",
            "linewidths": 1.0,
            "alpha": 0.75,
        }

    fig, _axes = mpf.plot(data, **kwargs)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, bbox_inches="tight", dpi=150)
    plt.close(fig)
    return True


def leg_description(trade):
    instrument = trade_instrument(trade)
    expiry = instrument.get("expiration_date")
    strike = instrument.get("strike")
    option_type = instrument.get("type")
    return " ".join(str(part) for part in (expiry, strike, option_type) if part is not None) or "unknown"


def html_report(
    trade_key,
    record,
    selected_trade,
    expiry,
    pre_chart,
    post_chart,
    pre_limitations,
    post_limitations,
):
    pre = record.get("pre-trade", {})
    post = record.get("post-trade", {})
    instrument = trade_instrument(selected_trade)
    analysis = pre.get("analysis", {})
    post_analysis = post.get("analysis", {})
    profitability = post.get("profitability", {})

    rows = [
        ("Trade key", trade_key),
        ("Ticker", pre.get("ticker") or post.get("ticker")),
        ("Underlying", pre.get("underlying")),
        ("Trade datetime", pre.get("trade_datetime") or post.get("trade_datetime")),
        ("Expiry", expiry),
        ("Measured/open leg", leg_description(selected_trade)),
        ("Quantity", selected_trade.get("quantity_contracts")),
        ("Premium/share", fmt_money(price_value(selected_trade, "price_per_share", "premium_paid_per_share"))),
        ("Premium/contract", fmt_money(price_value(selected_trade, "price_per_contract", "premium_paid_per_contract"))),
        ("Notional", fmt_money(selected_trade.get("notional_value_usd"))),
        ("Trade type", ", ".join(analysis.get("trade_type") or [])),
        ("Payoff timeline", analysis.get("payoff_timeline")),
        ("Confidence", analysis.get("confidence")),
        ("Verdict/status", f"{fmt(profitability.get('verdict'))} / {fmt(profitability.get('status'))}"),
        ("Return percent", fmt_percent(profitability.get("return_percent"))),
    ]

    limitation_items = pre_limitations + post_limitations
    limitation_html = ""
    if limitation_items:
        limitation_html = "<section><h2>Data limitations</h2><ul>" + "".join(
            f"<li>{html.escape(item)}</li>" for item in limitation_items
        ) + "</ul></section>"

    def image_block(label, path):
        if not path.exists():
            return f"<section><h2>{html.escape(label)}</h2><p>Chart was not generated.</p></section>"
        rel = os.path.relpath(path, HTML_DIR)
        return (
            f"<section><h2>{html.escape(label)}</h2>"
            f"<img src=\"{html.escape(str(rel))}\" alt=\"{html.escape(label)} chart\"></section>"
        )

    table = "\n".join(
        f"<tr><th>{html.escape(str(label))}</th><td>{html.escape(fmt(value))}</td></tr>"
        for label, value in rows
    )

    content = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(trade_key)} trade charts</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 32px; color: #111827; }}
    h1 {{ margin-bottom: 8px; }}
    h2 {{ margin-top: 28px; }}
    table {{ border-collapse: collapse; margin: 20px 0; min-width: 520px; }}
    th, td {{ border: 1px solid #d1d5db; padding: 8px 10px; text-align: left; vertical-align: top; }}
    th {{ background: #f3f4f6; width: 180px; }}
    img {{ display: block; max-width: 100%; height: auto; border: 1px solid #d1d5db; }}
    .summary {{ max-width: 980px; line-height: 1.45; }}
  </style>
</head>
<body>
  <h1>{html.escape(trade_key)}</h1>
  <table>{table}</table>
  <section class="summary">
    <h2>Pre-trade analysis</h2>
    <p>{html.escape(fmt(analysis.get("summary")))}</p>
    <h2>Post-trade analysis</h2>
    <p>{html.escape(fmt(post_analysis.get("performance_analysis")))}</p>
    <p>{html.escape(fmt(post_analysis.get("profit_loss_assessment")))}</p>
  </section>
  {limitation_html}
  {image_block("Pre-trade setup", pre_chart)}
  {image_block("Post-trade lifecycle", post_chart)}
</body>
</html>
"""
    HTML_DIR.mkdir(parents=True, exist_ok=True)
    output_path = HTML_DIR / f"{safe_name(trade_key)}.html"
    output_path.write_text(content)
    return output_path


def main():
    parser = argparse.ArgumentParser(description="Build daily candlestick snapshots for one analyzed trade.")
    parser.add_argument("trade_key", help="Parent trade key, for example TSLA-06-01-2026")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Analyzed JSON input file")
    args = parser.parse_args()

    input_path = args.input if args.input.is_absolute() else ROOT / args.input
    trade_key, record, _payload = load_trade(input_path, args.trade_key)
    pre = record.get("pre-trade", {})
    ticker = pre.get("ticker") or record.get("post-trade", {}).get("ticker")
    if not ticker:
        raise SystemExit(f"{trade_key}: missing ticker")

    trade_day = parse_day(pre.get("trade_datetime") or record.get("post-trade", {}).get("trade_datetime"))
    if not trade_day:
        raise SystemExit(f"{trade_key}: missing trade date")

    selected_trade = select_trade(record)
    instrument = trade_instrument(selected_trade)
    expiry = expiry_date(record, selected_trade)
    strike = instrument.get("strike")

    pre_start = trade_day - timedelta(days=60)
    pre_end = trade_day
    post_start = trade_day - timedelta(days=10)
    post_end = (expiry + timedelta(days=10)) if expiry else trade_day + timedelta(days=10)

    pre_data = download_prices(ticker, pre_start, pre_end)
    post_data = download_prices(ticker, post_start, post_end)
    pre_limitations = [f"Pre-trade chart: {item}" for item in chart_limitations(pre_data, pre_start, pre_end)]
    post_limitations = [f"Post-trade chart: {item}" for item in chart_limitations(post_data, post_start, post_end)]

    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    pre_chart = CHARTS_DIR / f"{safe_name(trade_key)}-pre-trade.png"
    post_chart = CHARTS_DIR / f"{safe_name(trade_key)}-post-trade.png"

    wrote_pre = render_chart(
        pre_data,
        pre_chart,
        f"{ticker} pre-trade setup ({trade_key})",
        trade_day,
        strike=strike,
    )
    wrote_post = render_chart(
        post_data,
        post_chart,
        f"{ticker} post-trade lifecycle ({trade_key})",
        trade_day,
        expiry,
        strike,
    )
    html_path = html_report(
        trade_key,
        record,
        selected_trade,
        expiry,
        pre_chart,
        post_chart,
        pre_limitations,
        post_limitations,
    )

    if wrote_pre:
        print(f"Wrote {pre_chart.relative_to(ROOT)}")
    else:
        print(f"Skipped {pre_chart.relative_to(ROOT)}: no price rows available")
    if wrote_post:
        print(f"Wrote {post_chart.relative_to(ROOT)}")
    else:
        print(f"Skipped {post_chart.relative_to(ROOT)}: no price rows available")
    print(f"Wrote {html_path.relative_to(ROOT)}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
