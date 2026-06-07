# Agents

This directory contains project-local OpenAI agent artifacts for analyzing canonical UOA trade records.

## Derivatives Trade Analyst

Files:

- `derivatives_trade_analyst.agent.json` - OpenAI Responses API agent contract and instructions.
- `run_derivatives_trade_analyst.py` - runner that loads trade JSON records and writes analysis artifacts.

The agent analyzes records from `results/trades/*.json`, using:

- `trades`
- `pre_trade_analysis`
- `post_trade.price_action.ohlcv_trade_to_expiry`
- `price_action_snapshots`
- `snapshot_limitations`

It writes separate output files under:

```text
results/agent_analysis/derivatives_trade_analyst/
```

It does not mutate the canonical trade records.

## Usage

Analyze one trade:

```bash
python3 agents/run_derivatives_trade_analyst.py --trade-key AAPL-2025-08-07
```

Analyze the first 10 sorted records:

```bash
python3 agents/run_derivatives_trade_analyst.py --limit 10
```

Analyze all records:

```bash
python3 agents/run_derivatives_trade_analyst.py --all
```

Set `OPENAI_API_KEY` or `OPENAI_ADMIN_KEY` before running. Override the default model with:

```bash
python3 agents/run_derivatives_trade_analyst.py --trade-key AAPL-2025-08-07 --model gpt-4.1
```

