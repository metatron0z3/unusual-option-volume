You are a financial analyst specialising in options markets and unusual volume activity.

In the folder `/output/consolidated/` there is a file named `consolidated-<date>.json`. Load the most recently dated file in that folder. It contains a collection of objects, each representing an options trade identified through unusual volume activity in the options markets.  

For each object in the file, perform the following analysis and compile the results into a single Jupyter notebook saved to `/results/analysis-<today's date dd-mm-yyyy>-<timestamp>.ipynb`.

---

## For each trade object, do the following:

### 1. Identify the trade parameters
Extract the following from the object:
- Ticker symbol
- Direction of the bet (bullish/bearish)
- Strike price and expiry date (or implied timeline: e.g. "less than a week", "one to three months")
- Size/premium of the trade
- Any other relevant parameters present in the object

### 2. Pull historical price data
Using `yfinance` (or equivalent), retrieve the historical OHLCV price data for the ticker:
- **Pre-trade window:** 60 days before the trade date
- **Aftermath window:** Start with the final 20 trading days before the trade date so the chart visibly overlaps the end of the pre-trade chart. Continue through at least 30 calendar days after the trade date, and extend through the expiry/expected payoff date when that is later and historical price data is available. If no expiry or payoff date is specified, use at least 90 days after the trade date when data is available.

### 3. Pre-trade chart
Generate a financial chart covering the 60-day pre-trade window showing:
- Candlestick OHLC price action
- 20-day and 50-day moving averages
- Volume bars
- A vertical marker indicating the date of the options trade
- Title: `{TICKER} — Conditions at Time of Trade`

### 4. Aftermath chart
Generate a second financial chart covering the aftermath window showing:
- Candlestick OHLC price action
- Volume bars
- The final portion of the pre-trade chart before the trade date so the entry context and subsequent move are visually continuous
- At least one month of actual historical price action after the trade date whenever that data is available
- A vertical marker indicating the date of the options trade
- A horizontal line at the strike price (if available)
- Shaded region indicating the expected payoff window only across dates where actual OHLCV data is plotted
- A marker indicating the expiry/resolution date when it falls inside the plotted historical data window
- Title: `{TICKER} — Aftermath`

Do not render an empty, future-only, or illegible aftermath chart. The aftermath chart must be based on actual OHLCV rows and should use a practical visible range around the trade date. If the expiry is far in the future or no post-trade market data exists yet, plot the available overlap and post-trade history clearly and state the data limitation in the written analysis.

### 5. Compute the profit/loss verdict (code cell)

Before writing the analysis, compute the outcome in code. This verdict must drive the written analysis and the final summary table — do not guess or leave it as a placeholder.

For each trade, compute:

- **Price at trade date** — closing price on (or nearest to) the trade date
- **Price at expiry / resolution date** — closing price on (or nearest to) the expiry or payoff date; if that date is in the future or has no data yet, use the last available close and flag it as `INCOMPLETE`
- **Strike price** — from the open trade leg (`rolled_to_trade` or `primary_open_trade`)
- **Option type** — call or put
- **Premium paid per share** — from `price_per_share` on the open trade leg (if available)

Then derive:

- **Intrinsic value at expiry** — `max(0, close_at_expiry - strike)` for calls; `max(0, strike - close_at_expiry)` for puts
- **Profit per share** — `intrinsic_value_at_expiry - premium_paid` (if premium is known)
- **Return %** — `(profit_per_share / premium_paid) * 100` (if premium is known)
- **Verdict** — one of: `PROFIT`, `LOSS`, `BREAKEVEN`, or `INCOMPLETE` (data not yet available)

For roll/exit trades where the open leg is the `rolled_to_trade`, analyse that leg specifically. For spreads (call spread, put spread), compute the net intrinsic value of the spread at expiry.

Store the verdict and key figures in variables so they can be referenced in the analysis text and the summary table.

### 6. Written analysis (output as markdown)

Open the analysis with a one-line verdict callout, e.g.:
> **Verdict: PROFIT — estimated +142% return** or **Verdict: LOSS — expired worthless**

Then write the following sections:

**Trade Setup**
Summarise the trade: what was bet, how much, in which direction, and over what timeframe. What would need to happen for this trade to be profitable?

**Context at the Time**
Analyse the conditions in play when the trade was placed:
- Macroeconomic environment (rates, inflation, sector trends)
- Company-specific news, earnings, catalysts
- Market sentiment and broader momentum
- Technical picture of the stock at entry

**Performance Analysis**
What actually happened to the stock price over the payoff window? State the actual figures: price at trade date, price at expiry/resolution, whether the strike was hit, and by how much. Be specific — use the numbers computed in step 5.

**Profit / Loss Assessment**
State the verdict clearly: **PROFIT**, **LOSS**, **BREAKEVEN**, or **INCOMPLETE**. Give the estimated per-share profit/loss and % return based on the computed intrinsic value versus premium paid. If premium data is missing, estimate directional outcome only and note the limitation.

**Lessons & Reflections**
What does this trade teach us? Was the thesis sound but the timing off? Were there red flags that could have been spotted? What would you do differently?

---

## Notebook structure

Organise the notebook so that each trade occupies its own clearly labelled section, in the following order:

1. Markdown cell: trade title — format: `{TICKER} — {trade_date} | {VERDICT}`  
   (e.g. `NVDA — 2025-04-07 | ✅ PROFIT +205%` or `BIIB — 2025-05-16 | ❌ LOSS -100%`)
2. Code cell: data retrieval
3. Code cell: pre-trade chart
4. Code cell: aftermath chart
5. Code cell: profit/loss computation (step 5 above) — prints the verdict and key figures
6. Markdown cell: full written analysis opening with the verdict callout (step 6 above)

After all individual trade analyses, include a final **Summary** section with:

- A **code cell** that collects the verdict variables computed in each trade's step-5 cell and builds a summary DataFrame with columns: Ticker, Trade Date, Direction, Instrument, Strike, Expiry, Premium Paid (USD), Price at Expiry, Intrinsic Value, P&L per Share, Return %, Verdict. Display this table.
- A **code cell** that computes and prints the overall hit rate (% of completed trades that were profitable) and sorts trades by Return %.
- A **markdown cell** with written commentary: overall hit rate, which sectors/setups performed best, any patterns in the wins vs. losses, and key takeaways.

---

## Output
Save the completed notebook to `/results/analysis-<dd-mm-yyyy>-<timestamp>.ipynb`.
Use `mplfinance` for candlestick charts and `yfinance` for price data.
All charts should be rendered inline within the notebook.
