You are a financial analyst specialising in options markets and unusual volume activity.

In the folder `/output/consolidated/` there are files named `consolidated-<date>-<time>.json`. Load the most recently dated file in that folder. It contains a collection of objects, each representing an options trade identified through unusual volume activity in the options markets.

For each object in the file, perform the following analysis on the contents of the `"pre-trade"` object, compile the results and add a `"post-trade"` object after `"pre-trade"`

The `"post-trade"` object's primary purpose is to determine ultimate option profitability for each measured open trade leg at expiry or its stated resolution date. Treat pre-trade context, news, and technical charts as supporting material. Do not substitute stock direction, strike touches, intraday option value, or unusual-volume conviction for the final profit/loss verdict.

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


### 5. Compute the profit/loss verdict

Before writing the analysis, compute the outcome in code. This verdict must drive the written analysis and the final summary table — do not guess or leave it as a placeholder.

The default profitability basis is expiry/resolution intrinsic value after premium paid:
- A trade is `PROFIT` only when the completed option or spread intrinsic value at expiry/resolution exceeds the premium paid for the measured open leg.
- A stock move in the expected direction or a strike touch before expiry is not enough by itself.
- If an option was rolled, evaluate the new open leg selected for analysis unless the consolidated object provides complete realized exit proceeds for a closed leg.
- If a trade is still open, its resolution date is in the future, or required historical price data is unavailable, use `INCOMPLETE` instead of inferring a win.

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

## Output
Save the completed notebook to `/results/analysis-<dd-mm-yyyy>-<timestamp>.json`.
Use `mplfinance` for candlestick charts and `yfinance` for price data.
All charts should be rendered inline within the notebook.
