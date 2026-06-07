# uoa-initial-trade-v1 / final_record_normalization

Normalize the final JSON record to the canonical UOA schema.

Rules:
- trade_key must be `TICKER-YYYY-MM-DD`.
- uuid must be deterministic from youtube_video_id, ticker, and primary_trade_date.
- Preserve video_release_date separately from primary_trade_date.
- Keep fields nullable when unsupported.
- Do not include post-trade profitability analysis.
