# Thinkorswim MCP Integration

This project connects to the sibling Thinkorswim MCP repo at:

`/Users/maurice/Documents/Code/mcp/thinkorswim_mcp`

The server connection is configured in `config/thinkorswim_mcp.json`. The current bridge intentionally writes imported Schwab/Thinkorswim lifecycle and validation evidence as sidecar JSON under `results/thinkorswim_lifecycle/` instead of mutating canonical trade records. The canonical `post_trade` schema is still narrow, and the Thinkorswim export payload should stabilize before adding these fields to each trade object.

This repo owns the validation gate. `thinkorswim_mcp` should provide the market-data evidence needed to validate a trade extracted from YouTube; it should not decide whether this repo accepts, corrects, or quarantines the extracted trade.

## Local Commands

Build a request manifest for the Thinkorswim MCP server:

```bash
python3 uov_cli.py tos-request-manifest
```

Build a small sample:

```bash
python3 uov_cli.py tos-request-manifest --limit 10
```

Import a lifecycle export produced by the Thinkorswim MCP server:

```bash
python3 uov_cli.py tos-import-lifecycle /path/to/uoa_lifecycle_export.json
```

Validate imported Thinkorswim evidence against extracted UOA trade records:

```bash
python3 uov_cli.py tos-validate-trades
```

Validate one trade:

```bash
python3 uov_cli.py tos-validate-trades --trade-key AAPL-2025-08-07
```

List tools exposed by the configured MCP server:

```bash
python3 uov_cli.py tos-list-tools
```

## Expected Server Tools

The Thinkorswim MCP repo plan expects these `uoa_` tools:

- `uoa_register_trade_batch`
- `uoa_collect_trade_validation_data`
- `uoa_export_trade_validation_data`
- `uoa_collect_trade_lifecycle`
- `uoa_get_trade_lifecycle`
- `uoa_export_trade_lifecycle_batch`

The implementation plan for that repo is:

`/Users/maurice/Documents/Code/mcp/thinkorswim_mcp/UOA_LIFECYCLE_DATA_PLAN.md`

## Export Shape

The importer accepts either `records` or `trade_lifecycle_records`:

```json
{
  "generated_at": "2026-06-07T00:00:00Z",
  "source": "thinkorswim_mcp",
  "records": [
    {
      "trade_key": "AAPL-2025-08-07",
      "ticker": "AAPL",
      "legs": [],
      "validation_market_data": {
        "contracts": []
      },
      "option_lifecycle_snapshots": [],
      "underlying_lifecycle_bars": [],
      "lifecycle_metrics": {},
      "quality_audit": []
    }
  ]
}
```
