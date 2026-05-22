import base64
import io
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/private/tmp/matplotlib-codex")

import matplotlib.pyplot as plt
import mplfinance as mpf
import nbformat as nbf
import yfinance as yf


TODAY = date.today()
INPUT_DIR = Path("output") / "consolidated"
RESULTS_DIR = Path("results")
RESULTS_DIR.mkdir(exist_ok=True)


def parse_date(value):
    if not value:
        return None
    return datetime.fromisoformat(str(value).split("T")[0]).date()


def payoff_end(trade_date, timeline, expiry):
    if expiry:
        return expiry
    days = {
        "less than a week": 7,
        "a week to a month": 30,
        "one to three months": 90,
        "longer than three months": 180,
    }.get(timeline, 90)
    return trade_date + timedelta(days=days)


def pick_trade(trades):
    for role in ("primary_open_trade", "rolled_to_trade"):
        for trade in trades:
            if trade.get("role") == role:
                return trade
    return trades[0] if trades else {}


def trade_direction(item, instrument):
    types = item.get("analysis", {}).get("trade_type", [])
    if "bearish" in types:
        return "bearish"
    if "bullish" in types:
        return "bullish"
    if instrument.get("type") == "put":
        return "bearish"
    if instrument.get("type") == "call":
        return "bullish"
    return "unknown"


def latest_consolidated():
    files = sorted(INPUT_DIR.glob("consolidated-*.json"))
    if not files:
        raise FileNotFoundError(f"No consolidated-*.json files found in {INPUT_DIR}")
    return files[-1]


def download_prices(ticker, start, end):
    data = yf.download(
        ticker,
        start=start.isoformat(),
        end=(min(end, TODAY) + timedelta(days=1)).isoformat(),
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    if getattr(data.columns, "nlevels", 1) > 1:
        data.columns = data.columns.get_level_values(0)
    return data.dropna(how="all")


def nearest_close(data, target):
    if data.empty:
        return None, None
    dates = [idx.date() for idx in data.index]
    positions = [index for index, value in enumerate(dates) if value >= target]
    pos = positions[0] if positions else len(dates) - 1
    return dates[pos], float(data.iloc[pos]["Close"])


def last_close(data):
    if data.empty:
        return None, None
    return data.index[-1].date(), float(data.iloc[-1]["Close"])


def render_chart(data, title, marker=None, resolution=None, strike=None, shade=None, mav=None):
    if data.empty:
        return None

    plot_data = data.copy()
    plot_data.index = plot_data.index.tz_localize(None)
    kwargs = {
        "type": "candle",
        "volume": True,
        "title": title,
        "style": "yahoo",
        "returnfig": True,
        "figsize": (10, 6),
        "warn_too_much_data": 10000,
    }
    if mav:
        kwargs["mav"] = mav
    if strike is not None:
        kwargs["hlines"] = {
            "hlines": [strike],
            "colors": ["#2ca02c"],
            "linestyle": "--",
            "linewidths": 1.0,
        }
    visible_markers = []
    marker_colors = []
    marker_styles = []
    if marker is not None:
        marker_ts = datetime.combine(marker, datetime.min.time())
        if plot_data.index.min() <= marker_ts <= plot_data.index.max():
            visible_markers.append(marker_ts)
            marker_colors.append("#d62728")
            marker_styles.append("--")
    if resolution is not None:
        resolution_ts = datetime.combine(resolution, datetime.min.time())
        if plot_data.index.min() <= resolution_ts <= plot_data.index.max():
            visible_markers.append(resolution_ts)
            marker_colors.append("#9467bd")
            marker_styles.append(":")
    if visible_markers:
        kwargs["vlines"] = {
            "vlines": visible_markers,
            "colors": marker_colors,
            "linestyle": marker_styles,
            "linewidths": 1.1,
        }

    fig, axes = mpf.plot(plot_data, **kwargs)
    if shade and axes:
        start, end = shade
        visible_start = max(start, plot_data.index.min().date())
        visible_end = min(end, TODAY, plot_data.index.max().date())
        if visible_start <= visible_end:
            axes[0].axvspan(visible_start, visible_end, color="#ffd166", alpha=0.18)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=140)
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def output_cell(source, image=None):
    cell = nbf.v4.new_code_cell(source)
    if image:
        cell["execution_count"] = 1
        cell["outputs"] = [
            nbf.v4.new_output(
                "display_data",
                data={"image/png": image},
                metadata={},
            )
        ]
    return cell


def fmt_money(value):
    return "unknown" if value is None else f"${value:,.2f}"


def fmt_pct(value):
    return "unknown" if value is None else f"{value:.1f}%"


def estimate_option_return(trade, final_close):
    instrument = trade.get("instrument", {})
    strike = instrument.get("strike")
    premium = trade.get("price_per_contract")
    if strike is None or not premium or final_close is None:
        return None
    if instrument.get("type") == "put":
        intrinsic = max(0, strike - final_close) * 100
    else:
        intrinsic = max(0, final_close - strike) * 100
    return ((intrinsic - premium) / premium) * 100


def markdown_table(rows):
    if not rows:
        return ""
    headers = list(rows[0].keys())
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in rows:
        values = [str(row.get(header, "")).replace("|", "\\|") for header in headers]
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def analysis_markdown(item, trade, metrics):
    instrument = trade.get("instrument", {})
    return f"""### Trade Setup
{item.get("ticker")} ({item.get("underlying")}) was analyzed as a **{metrics["direction"]}** options trade. The primary leg used for measurement is `{instrument.get("symbol_text")}`, strike `{instrument.get("strike")}`, expiring `{instrument.get("expiration_date")}`. Quantity is `{trade.get("quantity_contracts")}` and premium/notional is {fmt_money(trade.get("notional_value_usd"))}. The source summary says: {item.get("analysis", {}).get("summary")}

### Context at the Time
The trade was placed on `{item.get("trade_datetime")}`. The pre-trade chart shows the 60-day technical setup, including 20-day and 50-day moving averages and volume. Broader macro, sector, and catalyst context is limited to what is present in the consolidated trade object and the price data.

### Performance Analysis
The nearest available entry close was {fmt_money(metrics["entry_close"])}. The latest/expiry-window close used for assessment was {fmt_money(metrics["final_close"])}, an underlying move of {fmt_pct(metrics["move_pct"])}. Strike hit during the measured window: `{metrics["hit_strike"]}`. Status: `{metrics["status"]}`.

### Profit / Loss Assessment
Estimated outcome: **{metrics["outcome"]}**. Estimated option return where enough data exists: `{metrics["option_return"]}`. This uses intrinsic value at expiry/latest close and does not model implied volatility, bid/ask spread, early exits, or full multi-leg spread behavior.

### Lessons & Reflections
The main lesson is to separate unusual size from probability. Direction, distance to strike, time to expiry, and catalyst timing all matter. Rolled trades may have protected prior profits even when the measured primary leg alone does not fully describe the whole strategy."""


def notebook_output_path():
    return RESULTS_DIR / f"analysis-{TODAY.strftime('%d-%m-%Y')}.ipynb"


def build_notebook():
    source = latest_consolidated()
    consolidated = json.loads(source.read_text())
    nb = nbf.v4.new_notebook()
    nb["metadata"]["kernelspec"] = {
        "display_name": "Python 3",
        "language": "python",
        "name": "python3",
    }
    nb["metadata"]["language_info"] = {
        "name": "python",
        "pygments_lexer": "ipython3",
    }
    nb.cells.append(
        nbf.v4.new_markdown_cell(
            f"# Unusual Options Trade Analysis\n\n"
            f"Source: `{source}`\n\n"
            f"Generated: {TODAY.strftime('%d-%m-%Y')}"
        )
    )

    summary = []
    for item in consolidated.values():
        trade = pick_trade(item.get("trades", []))
        instrument = trade.get("instrument", {})
        trade_date = parse_date(item.get("trade_datetime"))
        expiry = parse_date(instrument.get("expiration_date"))
        end_date = payoff_end(
            trade_date,
            item.get("analysis", {}).get("payoff_timeline"),
            expiry,
        )
        start_date = trade_date - timedelta(days=60)
        prices = download_prices(
            item["ticker"],
            start_date,
            max(end_date, trade_date + timedelta(days=30)),
        )
        if not prices.empty:
            prices["MA20"] = prices["Close"].rolling(20).mean()
            prices["MA50"] = prices["Close"].rolling(50).mean()

        pre = prices[prices.index.date <= trade_date].tail(60) if not prices.empty else prices
        post = prices[prices.index.date >= trade_date] if not prices.empty else prices
        context = prices[prices.index.date < trade_date].tail(20) if not prices.empty else prices
        aftermath = context._append(post) if not context.empty else post
        aftermath = aftermath[~aftermath.index.duplicated(keep="last")]
        entry_date, entry_close = nearest_close(prices, trade_date)
        _, final_close = last_close(post if not post.empty else prices)
        direction = trade_direction(item, instrument)
        move_pct = (
            None
            if not entry_close or final_close is None
            else ((final_close - entry_close) / entry_close) * 100
        )
        strike = instrument.get("strike")
        if post.empty or strike is None:
            hit_strike = None
        elif direction == "bearish":
            hit_strike = bool((post["Low"] <= strike).any())
        else:
            hit_strike = bool((post["High"] >= strike).any())

        option_return = estimate_option_return(trade, final_close)
        favorable = move_pct is not None and (
            (direction == "bullish" and move_pct > 0)
            or (direction == "bearish" and move_pct < 0)
        )
        outcome = (
            "profit likely"
            if (option_return is not None and option_return > 0)
            or (option_return is None and favorable)
            else "loss likely"
        )
        status = (
            "resolved"
            if end_date <= TODAY
            else "unresolved; assessed through latest available close"
        )
        if end_date > TODAY:
            outcome = "unresolved"

        metrics = {
            "direction": direction,
            "entry_close": entry_close,
            "final_close": final_close,
            "move_pct": move_pct,
            "hit_strike": hit_strike,
            "status": status,
            "outcome": outcome,
            "option_return": "n/a" if option_return is None else f"{option_return:.1f}%",
        }
        pre_image = render_chart(
            pre,
            f"{item['ticker']} - Conditions at Time of Trade",
            marker=entry_date,
            mav=(20, 50),
        )
        post_image = render_chart(
            aftermath,
            f"{item['ticker']} - Aftermath",
            marker=entry_date,
            resolution=end_date,
            strike=strike,
            shade=(trade_date, end_date),
        )

        nb.cells.append(nbf.v4.new_markdown_cell(f"## {item['ticker']} - {trade_date}"))
        nb.cells.append(
            output_cell(
                f"""import yfinance as yf
ticker = {item['ticker']!r}
trade_date = {trade_date.isoformat()!r}
end_date = {min(end_date, TODAY).isoformat()!r}
prices = yf.download(ticker, start={(trade_date - timedelta(days=60)).isoformat()!r}, end={(min(end_date, TODAY) + timedelta(days=1)).isoformat()!r}, auto_adjust=False, progress=False)
prices.tail()"""
            )
        )
        nb.cells.append(output_cell(f"# Pre-trade candlestick chart for {item['ticker']}", pre_image))
        nb.cells.append(output_cell(f"# Aftermath candlestick chart for {item['ticker']}", post_image))
        nb.cells.append(nbf.v4.new_markdown_cell(analysis_markdown(item, trade, metrics)))
        summary.append(
            {
                "ticker": item["ticker"],
                "direction": direction,
                "outcome": outcome,
                "estimated_return": metrics["option_return"],
                "underlying_move": fmt_pct(move_pct),
            }
        )

    resolved = [row for row in summary if row["outcome"] != "unresolved"]
    wins = [row for row in resolved if row["outcome"] == "profit likely"]
    hit_rate = 0 if not resolved else len(wins) / len(resolved) * 100
    nb.cells.append(
        nbf.v4.new_markdown_cell(
            f"""## Summary

{markdown_table(summary)}

Overall hit rate across resolved trades: **{hit_rate:.1f}%**.

Key patterns:
- The dataset is dominated by bullish call buys and bullish rolls.
- Trades with future expiries are marked unresolved and assessed only through available price data.
- Rolled trades need strategy-level interpretation because the measured leg may not capture already-locked gains.
- Large premium should be treated as a signal to investigate, not as standalone confirmation."""
        )
    )

    output = notebook_output_path()
    nbf.write(nb, output)
    return output


if __name__ == "__main__":
    print(build_notebook())
