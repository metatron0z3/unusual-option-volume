# Combined Trade Results And Chart Snapshots

## Summary
Create a Python workflow that first consolidates existing `/results/analyzed-*.json` files into one clean trade dataset, then generates per-trade daily candlestick PNGs and an HTML report for a requested parent trade key.

Primary commands:

```bash
python combine_analyzed_results.py
python build_trade_charts.py TSLA-06-01-2026
python build_trade_charts.py TSLA-06-01-2026 --input results/analyzed-combined.json
```

## Combined Results
- Add `combine_analyzed_results.py`.
- Read every `results/analyzed-*.json` file except `results/analyzed-combined.json`.
- Save the clean merged object to `results/analyzed-combined.json`.
- Treat the parent object key, such as `TSLA-06-01-2026`, as the unique identifier.
- If the same parent key appears in more than one source file, exclude it from the combined JSON and write each conflicting version to `results/duplicates/<trade_key>/<source_file>.json`.
- Write `results/duplicates/manifest.json` listing duplicate keys, source files, and unreadable inputs.
- If any source JSON file or trade object cannot be read or parsed cleanly, skip it from combined output and write the problematic payload or error metadata into `results/duplicates/unreadable/`.

## Chart Generator
- Add `build_trade_charts.py`.
- Default input: `results/analyzed-combined.json`.
- Require a single parent trade key argument and resolve it by exact key match.
- Use `yfinance` for daily OHLCV data and `mplfinance`/`matplotlib` for PNG candlestick rendering.
- Outputs:
  - `results/charts/<trade_key>-pre-trade.png`
  - `results/charts/<trade_key>-post-trade.png`
  - `results/html/<trade_key>.html`

## Chart Behavior
- `pre-trade` chart: 60 calendar days before `pre-trade.trade_datetime` through the trade date, using 1-day candles.
- `post-trade` chart: 10 calendar days before trade date through option expiry plus 10 calendar days, using 1-day candles.
- Show volume on both charts.
- Draw dotted vertical lines for trade date and expiry where applicable.
- Draw a horizontal strike line when the measured/open option strike is available.
- Expiry source: `post-trade.measured_trade.instrument.expiration_date`; fallback to the first viable `pre-trade.trades[*].instrument.expiration_date`.
- If Yahoo returns partial data, render available candles and note the limitation in the HTML.

## HTML Report
- Include key trade details: ticker, underlying, trade datetime, expiry, measured/open leg, quantity, premium, notional, trade type, payoff timeline, confidence, verdict/status, and return percent when available.
- Include concise pre-trade and post-trade analysis text already present in the JSON.
- Display both generated PNGs clearly with captions: “Pre-trade setup” and “Post-trade lifecycle.”
- Use relative paths from `results/html` to `results/charts` so the HTML opens directly from disk.

## Test Plan
- Run `python combine_analyzed_results.py`.
- Verify `results/analyzed-combined.json` parses as JSON and contains only unique parent trade keys.
- Verify known duplicate keys are absent from the combined file and present under `results/duplicates/`.
- Run `python build_trade_charts.py TSLA-06-01-2026`.
- Verify both PNGs exist, are non-empty, and can be read as images.
- Verify the HTML exists and references both generated PNGs.
- Run with an invalid trade key and confirm it exits non-zero with close matching suggestions.

## Assumptions
- Duplicate parent keys represent data conflicts and should be quarantined, not merged.
- “Anything you can’t read” includes unreadable JSON files, malformed trade records, and records missing the required `pre-trade` or `post-trade` object.
- “60 days” and “10 days” mean calendar days; only market trading days produce candles.
- Filenames preserve the parent trade key except path-unsafe characters such as `/` and null bytes, which are replaced with `_`.
