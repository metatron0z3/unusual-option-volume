In the folder `/output/consolidated/` there are files named `consolidated-<date>-<time>.json`. Load the most recently dated file in that folder. It contains a collection of objects, each representing an options trade identified through unusual volume activity in the options markets

Each existing output JSON should already have a top-level `pre-trade` object. Use that object as the source of the measured trade parameters, then add a top-level `post-trade` object after it in the same JSON file. Do not replace, flatten, or rewrite the existing `pre-trade` object except when correcting invalid JSON that prevents the post-trade object from being added.

Analyze the files one by one in sorted order. For each folder, load its pre-trade analysis JSON, identify the open option leg to measure, retrieve the available post-trade price history, create that folder's `post-trade` object, validate the full JSON file, and then move to the next folder.

Place the resulting new objects into a file named: `analyzed-<date>-<time>.json` and place in the `/results` folder

Use the following JSON structure:

```json
{
  "post-trade": {
    "source_folder": "AI-01-06-25",
    "ticker": "AI",
    "trade_datetime": "2025-05-29T13:32:43",
    "measured_trade": {
      "role": "primary_open_trade",
      "instrument": {
        "expiration_date": "2025-06-20",
        "strike": 28,
        "type": "call",
        "symbol_text": "20 JUN 25 28 C"
      },
      "quantity_contracts": 38605,
      "premium_paid_per_share": 2.23,
      "premium_paid_per_contract": 223,
      "notional_value_usd": 8608915
    },
    "price_history": {
      "provider": "yfinance",
      "trade_date_close": {
        "date": "2025-05-29",
        "close": 24.1
      },
      "expiry_or_resolution_close": {
        "date": "2025-06-20",
        "close": 31.25,
        "is_final": true
      },
      "last_available_close": {
        "date": "2025-06-20",
        "close": 31.25
      },
      "strike_hit_during_payoff_window": true
    },
    "profitability": {
      "verdict": "PROFIT",
      "status": "completed",
      "basis": "expiry intrinsic value after premium paid",
      "intrinsic_value_per_share": 3.25,
      "profit_loss_per_share": 1.02,
      "return_percent": 45.74
    },
    "analysis": {
      "trade_setup": "Concise summary of the measured open trade and what needed to happen for it to be profitable.",
      "context_at_the_time": "Relevant macro, company, sentiment, and technical context available for the trade date.",
      "performance_analysis": "What the underlying did from the trade date through expiry or the resolution date, using the observed prices.",
      "profit_loss_assessment": "Clear explanation of the computed verdict, intrinsic value, premium, per-share P&L, and return.",
      "lessons_reflections": "Concise takeaway from the finished or incomplete trade.",
      "data_limitations": [],
      "confidence": "high"
    },
    "evidence": [
      {
        "source": "price_history",
        "provider": "yfinance",
        "note": "Daily closes were used for the trade-date and expiry profitability calculation."
      }
    ]
  }
}
```

Guidelines:
1. Iterate through the folders sequentially, one folder at a time.
2. Finish and validate one folder's complete JSON before starting the next folder.
3. Preserve the top-level `pre-trade` object and add `post-trade` as a sibling object after it.
4. Use the `pre-trade.trades` array as the source of option instrument, quantity, premium, notional value, and trade-role details.
5. Measure the open leg that determines the trade's forward outcome:
   - Prefer `rolled_to_trade` when the pre-trade analysis identifies a roll into a new open leg.
   - Otherwise prefer `primary_open_trade`.
   - Do not measure a `closing_trade`, `rolled_from_trade`, `prior_trade`, or `hedge` as the main leg unless the pre-trade object makes that leg the only supported open exposure.
6. Copy the selected measured leg into `post-trade.measured_trade`. Keep its original `role` and instrument values. Rename its premium fields to `premium_paid_per_share` and `premium_paid_per_contract` in the post-trade object.
7. Use actual historical daily OHLCV data from `yfinance` or an equivalent source for post-trade price observations.
8. Use the close on the trade date and the close on or nearest to expiry or the stated resolution date. Record the exact dates used.
9. The default profitability basis is expiry or resolution intrinsic value after premium paid:
   - For a call, intrinsic value per share is `max(0, close_at_expiry - strike)`.
   - For a put, intrinsic value per share is `max(0, strike - close_at_expiry)`.
   - Profit/loss per share is `intrinsic_value_per_share - premium_paid_per_share` when premium is known.
   - Return percent is `(profit_loss_per_share / premium_paid_per_share) * 100` when premium is known and non-zero.
10. `profitability.verdict` must be one of:
   - `PROFIT`
   - `LOSS`
   - `BREAKEVEN`
   - `INCOMPLETE`
11. Use `INCOMPLETE` when the trade is still open, the expiry or resolution date is in the future, final historical data is unavailable, required trade parameters are missing, or a spread/complex trade cannot be evaluated from supported legs.
12. A stock move in the expected direction, a strike touch before expiry, or unusual-volume conviction is not enough by itself for a `PROFIT` verdict.
13. If the measured open exposure is a supported spread, compute the spread's net intrinsic value at expiry and explain the calculation in `profit_loss_assessment`. If its legs or net premium are not clear from the pre-trade object, use `INCOMPLETE`.
14. Use `price_history.last_available_close` for the latest observed close when expiry data is unavailable, but keep `expiry_or_resolution_close.is_final` set to `false` and keep the verdict `INCOMPLETE`.
15. Set `price_history.strike_hit_during_payoff_window` to `true`, `false`, or `null` based only on available historical price rows and the measured strike.
16. Keep `analysis.trade_setup`, `context_at_the_time`, `performance_analysis`, `profit_loss_assessment`, and `lessons_reflections` concise and factual. Use the same subjects as the post-trade analysis in `prompts/analyze.md`: setup, entry context, actual performance, profitability, and lessons.
17. Note missing premium, missing expiry, unavailable price data, future expiry, unsupported spread structure, or uncertain news/context in `analysis.data_limitations`.
18. Use `analysis.confidence` as `high`, `medium`, or `low` based on the completeness of the trade fields and post-trade price data.
19. Only include claims that are supported by the pre-trade object, retrieved price history, or clearly cited post-trade research. Do not invent news, catalysts, payoff dates, option fills, exit proceeds, or option resale values.
20. Include brief evidence entries for the price-history source and any additional source used for material post-trade context.
21. If a value is not available, use `null`. If a limitation list has no items, use `[]`.
22. Validate that every updated output file remains valid JSON.
