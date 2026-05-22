Please look inside the `/z2LLM` folder. Iterate through those folders. Inside each file you will see a json object. Iterate through the items which use the convention `TickerSymbol-Date-Time`, where the ticker symbol is a 3 or 4 character all-caps stock symbol.

Each folder represents a video analysis of a specific set of unusual options volume trades. The folder name contains two elements: the ticker symbol of the underlying stock and the date associated with the video/trade set.

Each folder contains:
- `transcript.json`, an audio transcript of the video
- `frames/`, a folder containing screenshots from the matching video at 5 second intervals

Analyze the folders one by one in sorted order. For each folder, read its `transcript.json`, check the relevant frames when needed, create that folder's output JSON, validate it, and then move to the next folder.

Create one output JSON file per folder. The output file should use the original folder name and append `-analysis.json`.

For example:
`AI-01-06-25` should produce:
`AI-01-06-25-analysis.json`

Use the following JSON structure:

```json
{
  "pre-trade": {
    "source_folder": "AI-01-06-25",
    "ticker": "AI",
    "underlying": "C3.ai",
    "trade_datetime": "2025-05-29T13:32:43",
    "timezone": null,
    "trades": [
      {
        "role": "primary_open_trade",
        "instrument": {
          "expiration_date": "2025-06-20",
          "strike": 28,
          "type": "call",
          "symbol_text": "20 JUN 25 28 C"
        },
        "quantity_contracts": 38605,
        "price_per_share": 2.23,
        "price_per_contract": 223,
        "notional_value_usd": 8608915
      }
    ],
    "analysis": {
      "trade_type": ["bullish", "roll"],
      "summary": "Concise explanation of the trade as described in the transcript and visible frames.",
      "payoff_timeline": "a week to a month",
      "confidence": "high"
    },
    "evidence": [
      {
        "source": "transcript",
        "time_range_seconds": [298.6, 361.76],
        "note": "Transcript describes the roll into June 20 28 calls and calculates the approximate trade value."
      }
    ]
  },
}
```

Guidelines:
1. Iterate through the folders sequentially, one folder at a time.
2. Finish and validate one folder's JSON before starting the next folder.
3. Use a single `trades` array. Do not create separate arrays for instruments, quantities, and prices.
4. Each trade object should contain its own instrument, quantity, price, and notional value.
5. If the video describes multiple related option legs, include each as a separate object in `trades`.
6. Use the `role` field to distinguish the purpose of each leg, such as:
   - `primary_open_trade`
   - `closing_trade`
   - `rolled_from_trade`
   - `rolled_to_trade`
   - `prior_trade`
   - `hedge`
   - `unknown`
7. The option instrument must include:
   - expiration date
   - strike price
   - type: `call` or `put`
   - original symbol text if visible or stated
8. The trade type should be an array using concise labels such as:
   - `bullish`
   - `bearish`
   - `roll`
   - `exit`
   - `opening`
   - `closing`
   - `hedging`
   - `income`
   - `unknown`
9. The payoff timeline must be one of:
   - `less than a week`
   - `a week to a month`
   - `one to three months`
   - `longer than three months`
   - `unknown`
10. Only include data that is contained in the transcript, visible in the frames, or directly supports the video's stated analysis.
11. Do not infer unsupported trade details.
12. If a value is not available, use `null`.
13. Include brief evidence entries pointing to transcript timestamps or frame references where important details came from.
14. Validate that the output is valid JSON.
