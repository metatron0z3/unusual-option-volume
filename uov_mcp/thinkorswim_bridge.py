from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import ROOT, UovConfig
from .jsonio import read_json, write_json
from .store import TradeStore


DEFAULT_TOS_CONFIG_PATH = ROOT / "config" / "thinkorswim_mcp.json"


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_tos_config(path: Path | None = None) -> dict[str, Any]:
    return read_json(path or DEFAULT_TOS_CONFIG_PATH)


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _expiry_from_instrument(instrument: dict[str, Any]) -> str | None:
    expiry = instrument.get("expiration_date")
    if expiry:
        return str(expiry).split("T")[0]
    expiries = [str(item).split("T")[0] for item in instrument.get("expiration_dates") or [] if item]
    return min(expiries) if expiries else None


def _selected_trade(record: dict[str, Any]) -> dict[str, Any] | None:
    trades = [trade for trade in record.get("trades") or [] if isinstance(trade, dict)]
    if not trades:
        return None
    rank = {"rolled_to_trade": 0, "primary_open_trade": 1}
    return sorted(trades, key=lambda trade: rank.get(str(trade.get("role")), 99))[0]


def contract_request_from_record(record: dict[str, Any]) -> dict[str, Any]:
    trade = _selected_trade(record) or {}
    instrument = trade.get("instrument") or {}
    long_leg = instrument.get("long_leg") if isinstance(instrument.get("long_leg"), dict) else None
    short_leg = instrument.get("short_leg") if isinstance(instrument.get("short_leg"), dict) else None

    legs: list[dict[str, Any]] = []
    if instrument.get("strike") is not None and instrument.get("type"):
        legs.append(
            {
                "role": trade.get("role") or "primary_open_trade",
                "side": "long",
                "option_type": str(instrument.get("type")).upper()[0],
                "strike": instrument.get("strike"),
                "expiry": _expiry_from_instrument(instrument),
                "reported_price_per_share": trade.get("price_per_share"),
                "reported_price_per_contract": trade.get("price_per_contract"),
                "quantity_contracts": trade.get("quantity_contracts"),
                "source_symbol_text": instrument.get("symbol_text"),
            }
        )
    elif long_leg and short_leg:
        for side, leg in (("long", long_leg), ("short", short_leg)):
            legs.append(
                {
                    "role": trade.get("role") or "primary_open_trade",
                    "side": side,
                    "option_type": str(leg.get("type")).upper()[0] if leg.get("type") else None,
                    "strike": leg.get("strike"),
                    "expiry": _expiry_from_instrument(instrument),
                    "reported_price_per_share": trade.get("price_per_share"),
                    "reported_price_per_contract": trade.get("price_per_contract"),
                    "quantity_contracts": trade.get("quantity_contracts"),
                    "source_symbol_text": leg.get("symbol_text"),
                }
            )

    ohlcv = ((record.get("post_trade") or {}).get("price_action") or {}).get("ohlcv_trade_to_expiry") or {}
    return {
        "trade_key": record.get("trade_key"),
        "uuid": record.get("uuid"),
        "ticker": record.get("ticker"),
        "primary_trade_date": record.get("primary_trade_date"),
        "video_release_date": record.get("video_release_date"),
        "sector_tags": (record.get("sector") or {}).get("tags") or [],
        "underlying": record.get("underlying"),
        "source_video": record.get("source_video") or {},
        "selected_trade_role": trade.get("role"),
        "legs": legs,
        "requested_window": {
            "start_date": record.get("primary_trade_date"),
            "end_date": ohlcv.get("expiry_date") or (legs[0].get("expiry") if legs else None),
            "expiry_date": ohlcv.get("expiry_date") or (legs[0].get("expiry") if legs else None),
            "underlying_ohlcv_rows_available": ohlcv.get("row_count"),
            "underlying_complete_through_expiry": ohlcv.get("complete_through_expiry"),
        },
    }


def build_trade_lifecycle_request_manifest(
    *,
    tags_any: set[str] | None = None,
    limit: int | None = None,
    config: UovConfig | None = None,
    tos_config_path: Path | None = None,
) -> dict[str, Any]:
    tos_config = load_tos_config(tos_config_path)
    store = TradeStore(config)
    records = store.list_records()
    requests: list[dict[str, Any]] = []
    for record in records:
        tags = set((record.get("sector") or {}).get("tags") or [])
        if tags_any and not tags.intersection(tags_any):
            continue
        request = contract_request_from_record(record)
        if request["legs"]:
            requests.append(request)
        if limit is not None and len(requests) >= limit:
            break

    request_dir = ROOT / tos_config["uoa_contract"]["request_manifest_dir"]
    payload = {
        "generated_at": iso_now(),
        "source_project": "unusual-option-volume",
        "target_mcp_server": tos_config["server"]["name"],
        "requested_tools": tos_config["uoa_contract"]["expected_tools"],
        "filters": {"sector.tags_any": sorted(tags_any) if tags_any else None, "limit": limit},
        "count": len(requests),
        "requests": requests,
    }
    path = request_dir / f"uoa_trade_lifecycle_requests_{iso_now().replace(':', '').replace('-', '')}.json"
    write_json(path, payload)
    payload["path"] = _display_path(path)
    return payload


def import_trade_lifecycle_export(export_path: Path, *, tos_config_path: Path | None = None) -> dict[str, Any]:
    tos_config = load_tos_config(tos_config_path)
    payload = read_json(export_path)
    records = payload.get("records") or payload.get("trade_lifecycle_records") or []
    if not isinstance(records, list):
        raise ValueError("Thinkorswim lifecycle export must contain records or trade_lifecycle_records list")

    import_dir = ROOT / tos_config["uoa_contract"]["import_dir"]
    written: list[str] = []
    errors: list[dict[str, str]] = []
    for row in records:
        if not isinstance(row, dict):
            errors.append({"trade_key": "unknown", "error": "record is not an object"})
            continue
        trade_key = row.get("trade_key")
        if not trade_key:
            errors.append({"trade_key": "unknown", "error": "missing trade_key"})
            continue
        out_path = import_dir / f"{trade_key}.json"
        write_json(
            out_path,
            {
                "imported_at": iso_now(),
                "source_export": str(export_path),
                "source_server": tos_config["server"]["name"],
                "trade_key": trade_key,
                "data": row,
            },
        )
        written.append(_display_path(out_path))

    manifest = {
        "imported_at": iso_now(),
        "source_export": str(export_path),
        "records_seen": len(records),
        "records_written": len(written),
        "errors": errors,
        "written": written,
    }
    write_json(import_dir / "latest_import_manifest.json", manifest)
    return manifest


@dataclass(frozen=True)
class ThinkorswimMcpConnection:
    command: str
    args: list[str]
    cwd: Path
    env: dict[str, str]


def connection_from_config(path: Path | None = None) -> ThinkorswimMcpConnection:
    cfg = load_tos_config(path)["server"]
    env = {str(k): str(v) for k, v in (cfg.get("env") or {}).items()}
    return ThinkorswimMcpConnection(
        command=str(cfg["command"]),
        args=[str(arg) for arg in cfg.get("args") or []],
        cwd=Path(cfg.get("cwd") or cfg["repo_path"]),
        env=env,
    )


async def list_thinkorswim_tools(path: Path | None = None) -> list[str]:
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ModuleNotFoundError as exc:
        raise RuntimeError("Python package `mcp` is not installed in this environment") from exc

    conn = connection_from_config(path)
    params = StdioServerParameters(
        command=conn.command,
        args=conn.args,
        cwd=str(conn.cwd),
        env={**os.environ, **conn.env},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            return [tool.name for tool in tools.tools]


def list_thinkorswim_tools_sync(path: Path | None = None) -> list[str]:
    return asyncio.run(list_thinkorswim_tools(path))
