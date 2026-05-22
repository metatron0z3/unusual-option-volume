You are a financial analyst specialising in options markets and unusual volume activity.

In the folder `/output/consolidated/` there is a file named `consolidated-<date>.json`. Load the most recently dated file in that folder. It contains a collection of objects, each representing an options trade identified through unusual volume activity in the options markets.

For each object in the file, perform the following analysis and compile the results into a single Jupyter notebook saved to `/results/analysis-<today's date dd-mm-yyyy>.ipynb`.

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
- **Post-trade window:** From the trade date through to the expiry/expected payoff date (or 90 days if no date is specified)

### 3. Pre-trade chart
Generate a financial chart covering the 60-day pre-trade window showing:
- Candlestick OHLC price action
- 20-day and 50-day moving averages
- Volume bars
- A vertical marker indicating the date of the options trade
- Title: `{TICKER} — Conditions at Time of Trade`

### 4. Post-trade chart
Generate a second financial chart covering the post-trade window showing:
- Candlestick OHLC price action
- Volume bars
- A horizontal line at the strike price (if available)
- Shaded region indicating the expected payoff window
- A marker indicating the expiry/resolution date
- Title: `{TICKER} — Aftermath`

### 5. Written analysis (output as markdown)
Write the following sections for each trade:

**Trade Setup**
Summarise the trade: what was bet, how much, in which direction, and over what timeframe. What would need to happen for this trade to be profitable?

**Context at the Time**
Analyse the conditions in play when the trade was placed:
- Macroeconomic environment (rates, inflation, sector trends)
- Company-specific news, earnings, catalysts
- Market sentiment and broader momentum
- Technical picture of the stock at entry

**Performance Analysis**
What actually happened to the stock price over the payoff window? Did it move in the predicted direction? By how much? Did it hit the strike price?

**Profit / Loss Assessment**
Based on the price movement and the structure of the trade, assess whether the option buyer likely made or lost money. Estimate the approximate return if possible.

**Lessons & Reflections**
What does this trade teach us? Was the thesis sound but the timing off? Were there red flags that could have been spotted? What would you do differently?

---

## Notebook structure

Organise the notebook so that each trade occupies its own clearly labelled section, in the following order:

1. Markdown cell: trade title (ticker + date)
2. Code cell: data retrieval
3. Code cell: pre-trade chart
4. Code cell: post-trade chart
5. Markdown cell: full written analysis (Trade Setup → Lessons & Reflections)

After all individual trade analyses, include a final **Summary** section with:
- A table of all trades (ticker, direction, outcome: profit/loss, estimated return)
- Overall hit rate (% of trades that were profitable)
- Key patterns or themes observed across the dataset

---

## Output
Save the completed notebook to `/results/analysis-<dd-mm-yyyy>.ipynb`.
Use `mplfinance` for candlestick charts and `yfinance` for price data.
All charts should be rendered inline within the notebook.
