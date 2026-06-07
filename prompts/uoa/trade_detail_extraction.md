# uoa-initial-trade-v1 / trade_detail_extraction

Extract initial trade details from transcript, title, metadata, and available frames.

Return option legs with:
- role
- expiration date
- strike
- call/put type
- symbol text
- quantity
- price per share
- price per contract
- notional value

Use labels including bullish, bearish, opening, closing, roll, hedge, prior_trade_reference, and unknown.
Keep unsupported fields null.
