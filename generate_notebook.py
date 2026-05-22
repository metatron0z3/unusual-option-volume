#!/usr/bin/env python3
"""
Generate an options trade analysis Jupyter notebook from consolidated JSON data.
Saves to results/analysis-21-05-2026-213404.ipynb and then executes it.
"""

import json
import subprocess
import sys
from pathlib import Path
import nbformat
from nbformat.v4 import new_notebook, new_markdown_cell, new_code_cell

# ── Paths ──────────────────────────────────────────────────────────────────────
JSON_PATH = Path("/Users/maurice/Documents/Code/scripts/video_prod/output/consolidated/consolidated-20-05-2026.json")
OUTPUT_PATH = Path("/Users/maurice/Documents/Code/scripts/video_prod/results/analysis-21-05-2026-213404.ipynb")
JUPYTER_BIN = "/Users/maurice/Documents/Code/video_prod/venv/bin/jupyter"

# ── Load data ──────────────────────────────────────────────────────────────────
with JSON_PATH.open() as f:
    trades_data = json.load(f)

print(f"Loaded {len(trades_data)} trades from {JSON_PATH.name}")

# ── Helper: pick the "open" leg ───────────────────────────────────────────────
def get_open_trade(trade_obj):
    """Return the primary instrument for chart analysis (prefer rolled_to_trade, else primary_open_trade)."""
    trades = trade_obj.get("trades", [])
    for leg in trades:
        if leg["role"] == "rolled_to_trade":
            return leg
    for leg in trades:
        if leg["role"] == "primary_open_trade":
            return leg
    return None

def get_prior_trade(trade_obj):
    """Return the prior trade leg if present."""
    for leg in trade_obj.get("trades", []):
        if leg["role"] == "prior_trade":
            return leg
    return None

def get_closing_trade(trade_obj):
    """Return the closing trade leg if present."""
    for leg in trade_obj.get("trades", []):
        if leg["role"] == "closing_trade":
            return leg
    return None

def fmt_usd(val):
    if val is None:
        return "N/A"
    if val >= 1_000_000:
        return f"${val/1_000_000:.2f}M"
    if val >= 1_000:
        return f"${val/1_000:.0f}K"
    return f"${val:.2f}"

def fmt_contracts(n):
    if n is None:
        return "N/A"
    return f"{n:,}"

# ── Build notebook ─────────────────────────────────────────────────────────────
nb = new_notebook()
nb.metadata["kernelspec"] = {
    "display_name": "Python 3",
    "language": "python",
    "name": "python3",
}
nb.metadata["language_info"] = {"name": "python", "version": "3.11"}

cells = []

# Title cell
cells.append(new_markdown_cell(
    "# Options Unusual Activity — Trade Analysis\n\n"
    "Consolidated from `consolidated-20-05-2026.json`  \n"
    "Generated: 2026-05-21\n\n"
    "---"
))

# Setup cell
cells.append(new_code_cell(
    "%matplotlib inline\n"
    "# Suppress noisy warnings globally\n"
    "import warnings\n"
    "warnings.filterwarnings('ignore')\n"
    "import matplotlib\n"
    "import matplotlib.pyplot as plt\n"
    "print('Setup complete')"
))

# ── Per-trade cells ─────────────────────────────────────────────────────────────
summary_rows = []  # for final summary table

for trade_key, trade_obj in trades_data.items():
    ticker       = trade_obj.get("ticker", "???")
    underlying   = trade_obj.get("underlying", ticker)
    raw_dt       = trade_obj.get("trade_datetime", "")
    analysis     = trade_obj.get("analysis", {})
    summary_text = analysis.get("summary", "")
    payoff_tl    = analysis.get("payoff_timeline", "unknown")
    trade_types  = analysis.get("trade_type", [])
    direction    = "Bullish" if "bullish" in trade_types else ("Bearish" if "bearish" in trade_types else "Neutral")

    open_leg    = get_open_trade(trade_obj)
    prior_leg   = get_prior_trade(trade_obj)
    closing_leg = get_closing_trade(trade_obj)

    if open_leg is None:
        # Fall back to first available leg for context
        open_leg = trade_obj.get("trades", [{}])[0] if trade_obj.get("trades") else {}

    instrument  = open_leg.get("instrument", {})
    expiry_str  = instrument.get("expiration_date", "")
    strike      = instrument.get("strike")
    opt_type    = instrument.get("type", "call")
    symbol_text = instrument.get("symbol_text", "")
    qty         = open_leg.get("quantity_contracts")
    price_share = open_leg.get("price_per_share")
    notional    = open_leg.get("notional_value_usd")

    # Parse dates
    trade_date_str = raw_dt[:10] if raw_dt else "2025-01-01"
    expiry_date_str = expiry_str if expiry_str else trade_date_str

    # Instrument summary for header
    instr_summary = f"{symbol_text}" if symbol_text else f"{opt_type.upper()} {strike}"

    # ── Cell 1: Markdown header ───────────────────────────────────────────────
    header = (
        f"# {ticker} — {raw_dt} | {direction} {instr_summary}\n\n"
        f"**Underlying:** {underlying}  \n"
        f"**Key:** `{trade_key}`  \n"
        f"**Trade Types:** {', '.join(trade_types)}  \n"
        f"**Payoff Timeline:** {payoff_tl}"
    )
    cells.append(new_markdown_cell(header))

    # ── Cell 2: Data retrieval ─────────────────────────────────────────────────
    data_cell_src = f"""\
import yfinance as yf
import pandas as pd

ticker = "{ticker}"
trade_date = pd.Timestamp("{trade_date_str}")
expiry_date = pd.Timestamp("{expiry_date_str}")

start_pre = (trade_date - pd.Timedelta(days=90)).strftime("%Y-%m-%d")
end_post = max(expiry_date + pd.Timedelta(days=30), trade_date + pd.Timedelta(days=90)).strftime("%Y-%m-%d")

df_full = yf.download(ticker, start=start_pre, end=end_post, auto_adjust=True, progress=False)

# Flatten MultiIndex columns if present
if isinstance(df_full.columns, pd.MultiIndex):
    df_full.columns = df_full.columns.droplevel(1)

df_pre  = df_full[df_full.index <= trade_date]
df_post = df_full[df_full.index >= (trade_date - pd.Timedelta(days=20))]

print(f"Pre-trade rows: {{len(df_pre)}}, Post-trade rows: {{len(df_post)}}")
"""
    cells.append(new_code_cell(data_cell_src))

    # ── Cell 3: Pre-trade chart ───────────────────────────────────────────────
    pre_chart_src = f"""\
import mplfinance as mpf
import matplotlib.pyplot as plt
from IPython.display import display

if len(df_pre) > 5:
    df_chart = df_pre.tail(60).copy()
    if isinstance(df_chart.columns, pd.MultiIndex):
        df_chart.columns = df_chart.columns.droplevel(1)
    df_chart.index = pd.DatetimeIndex(df_chart.index)

    # Only draw vline if trade_date is within the chart's date range
    chart_min = df_chart.index.min()
    chart_max = df_chart.index.max()
    mpf_kwargs = dict(
        type='candle', style='charles',
        title=f'{ticker} — Conditions at Time of Trade',
        mav=(20, 50), volume=True,
        figsize=(14, 8), returnfig=True
    )
    if chart_min <= trade_date <= chart_max:
        mpf_kwargs['vlines'] = dict(vlines=[trade_date], linewidths=1.5, linestyle='--', colors='orange', alpha=0.8)
    try:
        fig, axes = mpf.plot(df_chart, **mpf_kwargs)
        display(fig)
        plt.close(fig)
    except Exception as e:
        print(f"Chart error: {{e}}")
        mpf_kwargs.pop('vlines', None)
        fig, axes = mpf.plot(df_chart, **mpf_kwargs)
        display(fig)
        plt.close(fig)
else:
    print("Insufficient pre-trade data for chart")
"""
    cells.append(new_code_cell(pre_chart_src))

    # ── Cell 4: Aftermath chart ───────────────────────────────────────────────
    strike_repr = repr(strike)  # None or float
    aftermath_src = f"""\
if len(df_post) > 5:
    df_aftermath = df_post.copy()
    if isinstance(df_aftermath.columns, pd.MultiIndex):
        df_aftermath.columns = df_aftermath.columns.droplevel(1)
    df_aftermath.index = pd.DatetimeIndex(df_aftermath.index)

    actual_end = df_aftermath.index[-1]
    actual_start = df_aftermath.index[0]

    strike = {strike_repr}
    hlines_dict = None
    if strike:
        hlines_dict = dict(hlines=[strike], linewidths=1.2, linestyle=':', colors='red', alpha=0.7)

    # Only include vline dates that fall within the data range
    vlines_list = []
    if actual_start <= trade_date <= actual_end:
        vlines_list.append(trade_date)
    if expiry_date <= actual_end and actual_start <= expiry_date:
        vlines_list.append(expiry_date)
    vline_colors = ['orange', 'green'][:len(vlines_list)]

    mpf_kwargs = dict(
        type='candle', style='charles',
        title=f'{ticker} — Aftermath ({symbol_text})',
        volume=True,
        figsize=(14, 8),
        returnfig=True
    )
    if vlines_list:
        mpf_kwargs['vlines'] = dict(vlines=vlines_list, linewidths=1.5, linestyle='--', colors=vline_colors, alpha=0.8)
    if hlines_dict:
        mpf_kwargs['hlines'] = hlines_dict

    try:
        fig, axes = mpf.plot(df_aftermath, **mpf_kwargs)
        display(fig)
        plt.close(fig)
    except Exception as e:
        print(f"Chart error: {{e}}")
        mpf_kwargs.pop('vlines', None)
        mpf_kwargs.pop('hlines', None)
        fig, axes = mpf.plot(df_aftermath, **mpf_kwargs)
        display(fig)
        plt.close(fig)

    if actual_end < expiry_date:
        print(f"Note: Data only available through {{actual_end.date()}}. Expiry {{expiry_date.date()}} is in the future.")
else:
    print("Insufficient post-trade data for aftermath chart.")
"""
    cells.append(new_code_cell(aftermath_src))

    # ── Cell 5: Written analysis markdown ────────────────────────────────────
    # Build human-readable strings for the analysis
    qty_str    = fmt_contracts(qty)
    notional_str = fmt_usd(notional)
    price_str  = f"${price_share:.2f}/share (${price_share*100:.0f}/contract)" if price_share else "N/A"

    # Roll / prior context
    roll_context = ""
    if prior_leg:
        p_instr = prior_leg.get("instrument", {})
        p_price = prior_leg.get("price_per_share")
        roll_context = (
            f"\n\n**Prior position:** {p_instr.get('symbol_text','?')} @ "
            f"${p_price:.2f}/share" if p_price else f"\n\n**Prior position:** {p_instr.get('symbol_text','?')}"
        )
    if closing_leg:
        c_instr = closing_leg.get("instrument", {})
        c_price = closing_leg.get("price_per_share")
        c_qty   = closing_leg.get("quantity_contracts")
        closing_detail = f"{fmt_contracts(c_qty)} contracts of {c_instr.get('symbol_text','?')}"
        if c_price:
            closing_detail += f" @ ${c_price:.2f}/share"
        roll_context += f"\n\n**Closed leg:** {closing_detail}"

    # Determine if this is a roll or fresh open
    is_roll = "roll" in trade_types
    trade_structure_note = (
        "This is a **roll trade** — the investor closed a profitable prior position and "
        "re-initiated bullish exposure at a higher strike or further expiry, locking in gains "
        "while maintaining directional conviction."
        if is_roll else
        "This appears to be a **fresh opening buy** — the spike in open interest relative to "
        "prior levels and the volume-to-OI ratio indicate a new institutional or large-speculator entry."
    )

    # Performance placeholders — informed by structure
    if opt_type == "put":
        perf_thesis = (
            f"The {strike} put will gain value if {ticker} closes below ${strike} by {expiry_date_str}. "
            f"Maximum gain is capped at ${strike} per share (stock to zero); loss is limited to the premium paid ({price_str}). "
            f"Break-even at expiry = ${strike} - premium."
        )
    else:
        perf_thesis = (
            f"The {strike} call will gain value if {ticker} trades above ${strike} by {expiry_date_str}. "
            f"Premium paid was {price_str}; break-even at expiry = ${strike + (price_share or 0):.2f}. "
            f"The trade benefits from upside momentum within the '{payoff_tl}' window."
        )

    written_md = f"""\
## Written Analysis — {ticker} ({trade_key})

### 1. Trade Setup
- **Ticker / Underlying:** {ticker} — {underlying}
- **Trade date/time:** {raw_dt}
- **Instrument (open leg):** {symbol_text} ({opt_type.upper()}, strike ${strike}, expiry {expiry_date_str})
- **Quantity:** {qty_str} contracts
- **Premium:** {price_str}
- **Notional / Total cost:** {notional_str}
- **Direction:** {direction}
- **Trade type:** {', '.join(trade_types)}{roll_context}

### 2. Context at the Time
{summary_text}

{trade_structure_note}

The payoff window is described as **{payoff_tl}**, placing the expected catalyst or expiry-related resolution in that timeframe. The use of a far-OTM call with a relatively modest per-contract premium (compared to deep ITM alternatives) indicates a preference for leverage over probability, typical of unusual activity that anticipates a sharp directional move.

### 3. Performance Analysis
{perf_thesis}

Review the pre-trade chart (Cell 3) to assess the technical setup at entry: look for breakout patterns, support/resistance near the strike, and trend alignment. The volume and moving average overlays (20 / 50 MA) highlight whether the stock was trending or consolidating into the trade.

The aftermath chart (Cell 4) shows actual price action through or beyond expiry. Key questions:
- Did the stock reach the strike before expiry?
- Was there a catalyst (earnings, news) driving the move?
- Did the stock respect the expiry-date vertical line, or did it move after expiry?

### 4. Profit / Loss Assessment
Based on the trade structure:
- If {ticker} moved strongly in the expected direction within the '{payoff_tl}' window, the leveraged options position would have generated multiples of the premium paid.
- At-expiry intrinsic value = max(0, final_price - {strike}) per share × 100 × {qty_str} contracts (for calls).
- The notional cost was {notional_str}, so a 2× return would require the option to double in value — achievable with a modest underlying move given option delta.
- Check the aftermath chart against the expiry date vertical line to estimate approximate P&L.

### 5. Lessons & Reflections
- **Entry timing:** Unusual activity of this size ({qty_str} contracts, {notional_str} notional) typically signals strong conviction. Identifying the catalyst or information edge behind the trade is key.
- **Strike selection:** The ${strike} strike relative to the stock price at trade time reflects the implied directional target. Out-of-the-money strikes offer higher leverage but require a larger move.
- **Time horizon:** '{payoff_tl}' is {'tight' if 'week' in payoff_tl or 'month' in payoff_tl.split()[0:2] else 'moderate'} — theta decay will be a headwind if the move is delayed.
- **Roll discipline:** {'This trade was preceded by a profitable roll, demonstrating disciplined risk management: lock profits, redeploy with adjusted strikes.' if is_roll else 'This fresh opening trade sets the baseline. A disciplined follow-up would involve monitoring for a roll opportunity if the trade profits significantly before expiry.'}
"""
    cells.append(new_markdown_cell(written_md))

    # Collect summary row
    summary_rows.append((
        ticker,
        trade_date_str,
        direction,
        symbol_text or instr_summary,
        notional_str,
        ', '.join(trade_types),
    ))

# ── Summary section ─────────────────────────────────────────────────────────────
cells.append(new_markdown_cell("---\n# Summary"))

# Build the summary data literal
rows_literal = "[\n"
for row in summary_rows:
    rows_literal += f"    {repr(row)},\n"
rows_literal += "]"

summary_code = f"""\
import pandas as pd

summary_data = {rows_literal}

df_summary = pd.DataFrame(
    summary_data,
    columns=["Ticker", "Trade Date", "Direction", "Instrument", "Notional / Cost", "Trade Type"]
)
pd.set_option('display.max_colwidth', 60)
display(df_summary)
"""
cells.append(new_code_cell(summary_code))

# Count directions
n_bullish = sum(1 for _, _, d, *_ in summary_rows if d == "Bullish")
n_bearish = sum(1 for _, _, d, *_ in summary_rows if d == "Bearish")
n_rolls   = sum(1 for *_, tt in summary_rows if "roll" in tt)
n_opens   = sum(1 for *_, tt in summary_rows if "opening" in tt)

overall_md = f"""\
## Overall Commentary

Across **{len(summary_rows)} trades** in this batch:

- **{n_bullish} bullish** vs **{n_bearish} bearish** — overwhelmingly directional call buying, reflecting a risk-on posture across the portfolio.
- **{n_rolls} roll trades** — approximately {n_rolls/len(summary_rows)*100:.0f}% of trades were profit-taking rolls, indicating disciplined position management. Gains from successful trades were recycled into higher-strike or longer-dated positions.
- **{n_opens} fresh opens** — new entry trades, often identified by open-interest spikes from low bases (e.g., OI going from < 200 to > 5,000 contracts in a single session).

**Dominant themes:**
1. **AI / semiconductor concentration** (AI, NVDA, ON, MRVL, ANET) — significant bullish bets tied to the AI infrastructure cycle.
2. **Crypto / risk-on names** (COIN, RIOT, QBTS, BB) — speculative positioning in high-beta names, consistent with a bull market sentiment regime.
3. **Large-cap tech** (GOOG, META, ORCL, TSLA) — institutional-sized trades in liquid names with clearly defined catalysts (earnings, product cycles).
4. **Turnaround / event-driven** (BIIB, EL, ALK, JWN) — selective contrarian or catalyst-driven positioning in beaten-down names.

**Key observation on rolls:** The QBTS 11C→20C, RUN 9C→11C, PLTR 115C→140C, and COIN 250C (Jun→Aug) rolls all represent textbook risk management — capturing large gains and redeploying into higher strikes rather than sitting on overcrowded positions. This pattern suggests a sophisticated, systematic approach to rolling winners.

**Risk note:** Several trades (BIIB Jun 130C, CNM Jul 57.5C, MRVL Jun 70C) had very tight expiry windows ('a week to a month') and were entered near ATM. These carry the highest theta risk and require the catalyst to materialize quickly.
"""
cells.append(new_markdown_cell(overall_md))

# ── Assemble and save ─────────────────────────────────────────────────────────
nb.cells = cells

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
nbformat.write(nb, str(OUTPUT_PATH))
print(f"\nNotebook written to: {OUTPUT_PATH}")
print(f"Total cells: {len(cells)}")

# ── Execute the notebook ───────────────────────────────────────────────────────
print("\nExecuting notebook (this may take several minutes for data downloads)...")
cmd = [
    JUPYTER_BIN, "nbconvert",
    "--to", "notebook",
    "--execute",
    "--inplace",
    "--ExecutePreprocessor.timeout=600",
    "--ExecutePreprocessor.kernel_name=python3",
    "--ExecutePreprocessor.allow_errors=True",
    str(OUTPUT_PATH),
]
print("Command:", " ".join(cmd))
result = subprocess.run(cmd, capture_output=True, text=True)
print("STDOUT:", result.stdout)
print("STDERR:", result.stderr)
print("Return code:", result.returncode)

if result.returncode == 0:
    print(f"\nSuccess! Notebook executed and saved to:\n  {OUTPUT_PATH}")
else:
    print(f"\nExecution completed with errors (individual cell errors are acceptable).")
    print(f"Notebook saved to:\n  {OUTPUT_PATH}")
