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
    for role in ("rolled_to_trade", "primary_open_trade"):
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
    def consolidated_timestamp(path):
        suffix = path.stem.removeprefix("consolidated-")
        for fmt in ("%d-%m-%Y-%H%M%S", "%d-%m-%Y"):
            try:
                return datetime.strptime(suffix, fmt)
            except ValueError:
                continue
        return datetime.min

    files = sorted(
        INPUT_DIR.glob("consolidated-*.json"),
        key=consolidated_timestamp,
    )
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
    pos = min(
        range(len(data)),
        key=lambda index: abs((data.index[index].date() - target).days),
    )
    return data.index[pos].date(), float(data.iloc[pos]["Close"])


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
            shaded_rows = [
                position
                for position, stamp in enumerate(plot_data.index)
                if visible_start <= stamp.date() <= visible_end
            ]
            if shaded_rows:
                # mplfinance uses compressed integer x positions when
                # non-trading days are hidden.
                axes[0].axvspan(
                    shaded_rows[0] - 0.5,
                    shaded_rows[-1] + 0.5,
                    color="#ffd166",
                    alpha=0.18,
                )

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


def option_intrinsic(instrument, close):
    strike = instrument.get("strike")
    if strike is None or close is None:
        return None
    if instrument.get("type") == "put":
        return max(0, strike - close)
    return max(0, close - strike)


def open_spread_hedge(item, open_trade):
    instrument = open_trade.get("instrument", {})
    for trade in item.get("trades", []):
        hedge = trade.get("instrument", {})
        if (
            trade.get("role") == "hedge"
            and hedge.get("type") == instrument.get("type")
            and hedge.get("expiration_date") == instrument.get("expiration_date")
        ):
            return trade
    return None


def calculate_result(item, trade, prices, end_date):
    instrument = trade.get("instrument", {})
    trade_date = parse_date(item.get("trade_datetime"))
    expiry = parse_date(instrument.get("expiration_date"))
    entry_date, entry_close = nearest_close(prices, trade_date)
    expected_date = expiry or end_date
    resolution_date, resolution_close = nearest_close(prices, expected_date)
    complete = expected_date <= TODAY and resolution_close is not None
    if not complete:
        resolution_date, resolution_close = last_close(prices)

    hedge = open_spread_hedge(item, trade)
    long_intrinsic = option_intrinsic(instrument, resolution_close)
    hedge_intrinsic = (
        option_intrinsic(hedge.get("instrument", {}), resolution_close)
        if hedge
        else 0
    )
    intrinsic = None if long_intrinsic is None else max(0, long_intrinsic - (hedge_intrinsic or 0))
    premium = trade.get("price_per_share")
    profit = None if intrinsic is None or premium is None else intrinsic - premium
    return_pct = None if profit is None or not premium else profit / premium * 100

    if not complete:
        verdict = "INCOMPLETE"
    elif profit is None:
        verdict = "PROFIT" if intrinsic and intrinsic > 0 else "LOSS"
    elif abs(profit) < 0.005:
        verdict = "BREAKEVEN"
    elif profit > 0:
        verdict = "PROFIT"
    else:
        verdict = "LOSS"

    strike = instrument.get("strike")
    strike_label = str(strike)
    if hedge:
        strike_label += f"/{hedge.get('instrument', {}).get('strike')}"
    return {
        "Ticker": item.get("ticker"),
        "Trade Date": trade_date.isoformat(),
        "Direction": trade_direction(item, instrument),
        "Instrument": instrument.get("symbol_text") or instrument.get("type", "option"),
        "Strike": strike_label,
        "Expiry": instrument.get("expiration_date") or end_date.isoformat(),
        "Premium Paid (USD)": premium,
        "Price at Trade": entry_close,
        "Price Date": entry_date.isoformat() if entry_date else None,
        "Price at Expiry": resolution_close,
        "Resolution Date": resolution_date.isoformat() if resolution_date else None,
        "Intrinsic Value": intrinsic,
        "P&L per Share": profit,
        "Return %": return_pct,
        "Verdict": verdict,
        "Option Type": instrument.get("type"),
        "Spread Hedge": hedge.get("instrument", {}).get("symbol_text") if hedge else None,
    }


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


def summary_markdown_rows(results):
    rows = []
    for result in results:
        rows.append(
            {
                "Ticker": result["Ticker"],
                "Trade Date": result["Trade Date"],
                "Instrument": result["Instrument"],
                "Premium": fmt_money(result["Premium Paid (USD)"]),
                "Expiry Price": fmt_money(result["Price at Expiry"]),
                "Intrinsic": fmt_money(result["Intrinsic Value"]),
                "P/L Share": fmt_money(result["P&L per Share"]),
                "Return": fmt_pct(result["Return %"]),
                "Verdict": result["Verdict"],
            }
        )
    return rows


def render_profitability_chart(results):
    completed = [
        result
        for result in results
        if result["Verdict"] != "INCOMPLETE" and result["Return %"] is not None
    ]
    if not completed:
        return None

    completed.sort(key=lambda result: result["Return %"])
    labels = [
        f"{result['Ticker']} {result['Trade Date']} {result['Instrument']}"
        for result in completed
    ]
    returns = [result["Return %"] for result in completed]
    colors = [
        "#2f855a" if result["Verdict"] == "PROFIT" else "#c53030"
        for result in completed
    ]
    fig_height = max(6, len(completed) * 0.34)
    fig, axis = plt.subplots(figsize=(12, fig_height))
    axis.barh(labels, returns, color=colors, alpha=0.9)
    axis.axvline(0, color="#1a202c", linewidth=1)
    axis.set_title("Ultimate Profitability by Trade at Expiry / Resolution")
    axis.set_xlabel("Estimated option return at expiry / resolution (%)")
    axis.grid(axis="x", alpha=0.25)
    for index, value in enumerate(returns):
        offset = max(abs(value) * 0.01, 2)
        axis.text(
            value + offset if value >= 0 else value - offset,
            index,
            f"{value:+.1f}%",
            va="center",
            ha="left" if value >= 0 else "right",
            fontsize=8,
        )
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=140)
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def outcome_phrase(result):
    if result["Verdict"] == "INCOMPLETE":
        return "payoff window is not fully resolved"
    if result["Return %"] is not None:
        return f"estimated {result['Return %']:+.1f}% return"
    if result["Intrinsic Value"]:
        return "finished in the money; premium unavailable"
    return "finished with no intrinsic value"


def analysis_markdown(item, trade, result, strike_hit):
    instrument = trade.get("instrument", {})
    payoff_need = "below" if instrument.get("type") == "put" else "above"
    hedge_note = (
        f" The computed intrinsic value nets the short hedge `{result['Spread Hedge']}`."
        if result["Spread Hedge"]
        else ""
    )
    return f"""> **Verdict: {result["Verdict"]} - {outcome_phrase(result)}**

### Trade Setup
{item.get("ticker")} ({item.get("underlying")}) was flagged as a **{result["Direction"]}** options trade. The measured open leg is `{instrument.get("symbol_text")}`, {trade.get("quantity_contracts")} contracts at {fmt_money(trade.get("price_per_share"))} per share and {fmt_money(trade.get("notional_value_usd"))} total premium/notional. It needed the underlying to finish {payoff_need} strike `{result["Strike"]}` by `{result["Expiry"]}` enough to overcome premium.{hedge_note}

### Context at the Time
The trade was placed on `{item.get("trade_datetime")}`. The source object says: {item.get("analysis", {}).get("summary")} The pre-trade chart provides the price trend, moving-average alignment, and volume context at entry. The consolidated input does not carry a dated macro calendar, rates/inflation snapshot, earnings record, or news feed, so those catalyst checks remain a limitation of this generated context section.

### Performance Analysis
The nearest trade-date close was {fmt_money(result["Price at Trade"])} on `{result["Price Date"]}`. The close used at expiry/resolution was {fmt_money(result["Price at Expiry"])} on `{result["Resolution Date"]}`. The measured strike was hit during plotted post-trade data: `{strike_hit}`. The result cell below uses the exact close, strike, option type, and premium figures.

### Profit / Loss Assessment
Verdict: **{result["Verdict"]}**. Intrinsic value is {fmt_money(result["Intrinsic Value"])} per share, estimated P/L is {fmt_money(result["P&L per Share"])} per share, and estimated return is {fmt_pct(result["Return %"])}. For `INCOMPLETE` trades the latest available close substitutes for a future or unavailable payoff date; for missing premium the notebook only supports a directional intrinsic-value assessment. This expiry-style estimate does not model early exits, bid/ask spread, or volatility value before expiry.

### Lessons & Reflections
Unusual size is a lead, not a probability estimate. Strike distance, premium, theta window, and catalyst timing decide whether a correct directional thesis pays. Rolled trades also need leg-level discipline: this notebook measures the new open leg, while gains locked in on a prior leg may change the strategy-level lesson."""


def notebook_output_path():
    timestamp = datetime.now().strftime("%H%M%S")
    return RESULTS_DIR / f"analysis-{TODAY.strftime('%d-%m-%Y')}-{timestamp}.ipynb"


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
    result_names = []
    for trade_index, item in enumerate(consolidated.values()):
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
        chart_end_date = max(end_date, trade_date + timedelta(days=30))
        prices = download_prices(
            item["ticker"],
            start_date,
            chart_end_date,
        )
        if not prices.empty:
            prices["MA20"] = prices["Close"].rolling(20).mean()
            prices["MA50"] = prices["Close"].rolling(50).mean()

        pre = prices[prices.index.date <= trade_date] if not prices.empty else prices
        post = prices[prices.index.date >= trade_date] if not prices.empty else prices
        context = prices[prices.index.date < trade_date].tail(20) if not prices.empty else prices
        aftermath = context._append(post) if not context.empty else post
        aftermath = aftermath[~aftermath.index.duplicated(keep="last")]
        direction = trade_direction(item, instrument)
        strike = instrument.get("strike")
        if post.empty or strike is None:
            hit_strike = None
        elif direction == "bearish":
            hit_strike = bool((post["Low"] <= strike).any())
        else:
            hit_strike = bool((post["High"] >= strike).any())

        result = calculate_result(item, trade, prices, end_date)
        result_name = f"trade_result_{trade_index}"
        result_names.append(result_name)
        pre_image = render_chart(
            pre,
            f"{item['ticker']} — Conditions at Time of Trade",
            marker=trade_date,
            mav=(20, 50),
        )
        post_image = render_chart(
            aftermath,
            f"{item['ticker']} — Aftermath",
            marker=trade_date,
            resolution=end_date,
            strike=strike,
            shade=(trade_date, end_date),
        )

        return_label = (
            f" {result['Return %']:+.1f}%"
            if result["Return %"] is not None and result["Verdict"] != "INCOMPLETE"
            else ""
        )
        nb.cells.append(
            nbf.v4.new_markdown_cell(
                f"## {item['ticker']} — {trade_date} | {result['Verdict']}{return_label}"
            )
        )
        nb.cells.append(
            output_cell(
                f"""import yfinance as yf
import pandas as pd
ticker = {item['ticker']!r}
trade_date = pd.Timestamp({trade_date.isoformat()!r})
expiry_date = pd.Timestamp({end_date.isoformat()!r})
prices = yf.download(
    ticker,
    start={(trade_date - timedelta(days=60)).isoformat()!r},
    end={(min(chart_end_date, TODAY) + timedelta(days=1)).isoformat()!r},
    auto_adjust=False,
    progress=False,
    threads=False,
)
if getattr(prices.columns, "nlevels", 1) > 1:
    prices.columns = prices.columns.get_level_values(0)
pre_prices = prices.loc[prices.index <= trade_date].copy()
aftermath_prices = prices.loc[prices.index >= trade_date - pd.Timedelta(days=35)].copy()
print(f"{{ticker}} rows: pre={{len(pre_prices)}}, aftermath={{len(aftermath_prices)}}")
prices.tail()"""
            )
        )
        nb.cells.append(
            output_cell(
                f"""import mplfinance as mpf
if pre_prices.empty:
    print("No pre-trade OHLCV rows available from yfinance.")
else:
    pre_chart_kwargs = dict(
        type="candle",
        volume=True,
        mav=(20, 50),
        style="yahoo",
        title="{item['ticker']} — Conditions at Time of Trade",
        figsize=(10, 6),
    )
    if pre_prices.index.min() <= trade_date <= pre_prices.index.max():
        pre_chart_kwargs["vlines"] = dict(vlines=[trade_date], colors=["#d62728"], linestyle="--")
    mpf.plot(pre_prices, **pre_chart_kwargs)""",
                pre_image,
            )
        )
        strike_source = "None" if strike is None else repr(strike)
        nb.cells.append(
            output_cell(
                f"""strike = {strike_source}
chart_kwargs = dict(
    type="candle",
    volume=True,
    style="yahoo",
    title="{item['ticker']} — Aftermath",
    figsize=(10, 6),
    returnfig=True,
)
if strike is not None:
    chart_kwargs["hlines"] = dict(hlines=[strike], colors=["#2ca02c"], linestyle="--")
if aftermath_prices.empty:
    print("No aftermath OHLCV rows available from yfinance; chart omitted.")
else:
    visible_dates = []
    visible_colors = []
    visible_styles = []
    if aftermath_prices.index.min() <= trade_date <= aftermath_prices.index.max():
        visible_dates.append(trade_date)
        visible_colors.append("#d62728")
        visible_styles.append("--")
    if aftermath_prices.index.min() <= expiry_date <= aftermath_prices.index.max():
        visible_dates.append(expiry_date)
        visible_colors.append("#9467bd")
        visible_styles.append(":")
    if visible_dates:
        chart_kwargs["vlines"] = dict(
            vlines=visible_dates,
            colors=visible_colors,
            linestyle=visible_styles,
        )
    fig, axes = mpf.plot(aftermath_prices, **chart_kwargs)
    visible_expiry = min(expiry_date, aftermath_prices.index.max())
    if aftermath_prices.index.min() <= visible_expiry <= aftermath_prices.index.max():
        shade_start = max(trade_date, aftermath_prices.index.min())
        shade_rows = [
            position
            for position, stamp in enumerate(aftermath_prices.index)
            if shade_start <= stamp <= visible_expiry
        ]
        if shade_rows:
            axes[0].axvspan(shade_rows[0] - 0.5, shade_rows[-1] + 0.5, color="#ffd166", alpha=0.18)
    fig""",
                post_image,
            )
        )
        hedge = open_spread_hedge(item, trade)
        hedge_strike = hedge.get("instrument", {}).get("strike") if hedge else None
        result_literal = repr(
            {
                key: value
                for key, value in result.items()
                if key
                in {
                    "Ticker",
                    "Trade Date",
                    "Direction",
                    "Instrument",
                    "Strike",
                    "Expiry",
                    "Premium Paid (USD)",
                }
            }
        )
        nb.cells.append(
            output_cell(
                f"""# Expiry-style verdict for the measured open leg.
option_type = {instrument.get("type")!r}
strike = {strike!r}
short_spread_strike = {hedge_strike!r}
premium_paid = {trade.get("price_per_share")!r}
price_at_trade = {result["Price at Trade"]!r}
price_at_expiry = {result["Price at Expiry"]!r}
resolution_complete = {result["Verdict"] != "INCOMPLETE"!r}

long_intrinsic = None
if price_at_expiry is not None and strike is not None:
    long_intrinsic = max(0, price_at_expiry - strike) if option_type == "call" else max(0, strike - price_at_expiry)
short_intrinsic = 0
if long_intrinsic is not None and short_spread_strike is not None:
    short_intrinsic = max(0, price_at_expiry - short_spread_strike) if option_type == "call" else max(0, short_spread_strike - price_at_expiry)
intrinsic_value = None if long_intrinsic is None else max(0, long_intrinsic - short_intrinsic)
profit_per_share = None if intrinsic_value is None or premium_paid is None else intrinsic_value - premium_paid
return_pct = None if profit_per_share is None or not premium_paid else profit_per_share / premium_paid * 100
if not resolution_complete:
    verdict = "INCOMPLETE"
elif profit_per_share is None:
    verdict = "PROFIT" if intrinsic_value > 0 else "LOSS"
elif abs(profit_per_share) < 0.005:
    verdict = "BREAKEVEN"
else:
    verdict = "PROFIT" if profit_per_share > 0 else "LOSS"

{result_name} = {result_literal}
{result_name}.update({{
    "Price at Expiry": price_at_expiry,
    "Intrinsic Value": intrinsic_value,
    "P&L per Share": profit_per_share,
    "Return %": return_pct,
    "Verdict": verdict,
}})
print({result_name})"""
            )
        )
        nb.cells.append(nbf.v4.new_markdown_cell(analysis_markdown(item, trade, result, hit_strike)))
        summary.append(result)

    nb.cells.append(nbf.v4.new_markdown_cell("## Summary"))
    nb.cells.append(
        output_cell(
            f"""import pandas as pd
summary_results = [{", ".join(result_names)}]
summary_columns = [
    "Ticker", "Trade Date", "Direction", "Instrument", "Strike", "Expiry",
    "Premium Paid (USD)", "Price at Expiry", "Intrinsic Value", "P&L per Share",
    "Return %", "Verdict",
]
summary_df = pd.DataFrame(summary_results)[summary_columns]
summary_df"""
        )
    )
    nb.cells.append(
        output_cell(
            """completed = summary_df[summary_df["Verdict"] != "INCOMPLETE"]
hit_rate = 0.0 if completed.empty else (completed["Verdict"] == "PROFIT").mean() * 100
print(f"Completed trades: {len(completed)} / {len(summary_df)}")
print(f"Overall hit rate: {hit_rate:.1f}%")
summary_df.sort_values("Return %", ascending=False, na_position="last")"""
        )
    )
    completed = [row for row in summary if row["Verdict"] != "INCOMPLETE"]
    wins = [row for row in completed if row["Verdict"] == "PROFIT"]
    hit_rate = 0 if not completed else len(wins) / len(completed) * 100
    nb.cells.append(
        nbf.v4.new_markdown_cell(
            f"""### Profitability Summary
{markdown_table(summary_markdown_rows(summary))}

### Summary Commentary
Completed-trade hit rate: **{hit_rate:.1f}%** ({len(wins)} profits among {len(completed)} completed legs; {len(summary) - len(completed)} incomplete).

The primary output of this notebook is ultimate option profitability for each measured open leg at expiry or the stated resolution date. A winning leg must finish with expiry intrinsic value above paid premium, so a stock that moved in the expected direction but stayed below option break-even still scores as a loss here. `INCOMPLETE` means the payoff window is unresolved or the required OHLCV history was unavailable."""
        )
    )
    profitability_image = render_profitability_chart(summary)
    nb.cells.append(
        output_cell(
            """# Final profitability chart.
completed_returns = summary_df[
    (summary_df["Verdict"] != "INCOMPLETE") & summary_df["Return %"].notna()
].sort_values("Return %")
colors = completed_returns["Verdict"].map({"PROFIT": "#2f855a"}).fillna("#c53030")
labels = (
    completed_returns["Ticker"]
    + " "
    + completed_returns["Trade Date"]
    + " "
    + completed_returns["Instrument"]
)
axis = completed_returns.assign(Label=labels).plot.barh(
    x="Label",
    y="Return %",
    color=colors.tolist(),
    legend=False,
    figsize=(12, max(6, len(completed_returns) * 0.34)),
    title="Ultimate Profitability by Trade at Expiry / Resolution",
)
axis.axvline(0, color="#1a202c", linewidth=1)
axis.set_xlabel("Estimated option return at expiry / resolution (%)")
axis.set_ylabel("")""",
            profitability_image,
        )
    )

    output = notebook_output_path()
    nbf.write(nb, output)
    return output


if __name__ == "__main__":
    print(build_notebook())
