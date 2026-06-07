from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import ROOT
from .jsonio import read_json, write_json
from .store import TradeStore
from .thinkorswim_bridge import contract_request_from_record, iso_now, load_tos_config


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _norm_type(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).upper()
    if text in {"CALL", "C"}:
        return "C"
    if text in {"PUT", "P"}:
        return "P"
    return text[:1] if text else None


def _date_text(value: Any) -> str | None:
    return str(value).split("T")[0] if value else None


def _extract_data(payload: dict[str, Any]) -> dict[str, Any]:
    return payload.get("data") if isinstance(payload.get("data"), dict) else payload


def _contracts_from_data(data: dict[str, Any]) -> list[dict[str, Any]]:
    containers = [
        data.get("validation_market_data"),
        data.get("contract_resolution"),
        data,
    ]
    contracts: list[dict[str, Any]] = []
    for container in containers:
        if not isinstance(container, dict):
            continue
        for key in ("contracts", "chain_contracts", "candidate_contracts", "resolved_contracts"):
            value = container.get(key)
            if isinstance(value, list):
                contracts.extend(item for item in value if isinstance(item, dict))
    snapshots = data.get("option_lifecycle_snapshots")
    if isinstance(snapshots, list):
        contracts.extend(item for item in snapshots if isinstance(item, dict))
    legs = data.get("legs")
    if isinstance(legs, list):
        contracts.extend(item for item in legs if isinstance(item, dict))
    return contracts


def _contract_field(contract: dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in contract:
            return contract[name]
    return None


def _find_contract(leg: dict[str, Any], contracts: list[dict[str, Any]], leg_index: int) -> dict[str, Any] | None:
    for contract in contracts:
        if _contract_field(contract, "leg_index") == leg_index:
            return contract

    target_expiry = _date_text(leg.get("expiry"))
    target_type = _norm_type(leg.get("option_type"))
    target_strike = _as_float(leg.get("strike"))
    for contract in contracts:
        expiry = _date_text(_contract_field(contract, "expiry", "expiration", "expiration_date"))
        option_type = _norm_type(_contract_field(contract, "option_type", "contract_type", "putCall", "put_call"))
        strike = _as_float(_contract_field(contract, "strike", "strikePrice", "strike_price"))
        if expiry == target_expiry and option_type == target_type and strike is not None and target_strike is not None:
            if abs(strike - target_strike) < 0.0001:
                return contract
    return None


def _check(status: str, name: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"status": status, "name": name, "message": message, "details": details or {}}


def _premium_unit_check(leg: dict[str, Any], contract: dict[str, Any] | None) -> dict[str, Any]:
    per_share = _as_float(leg.get("reported_price_per_share"))
    per_contract = _as_float(leg.get("reported_price_per_contract"))
    if per_share is None and per_contract is None:
        return _check("warn", "premium_present", "No reported premium was extracted from the video.")

    market_values = [
        _as_float(_contract_field(contract or {}, "mark", "mid", "last", "bid", "ask")),
        _as_float(_contract_field(contract or {}, "close_price", "close", "price")),
    ]
    market = next((value for value in market_values if value is not None and value > 0), None)

    if per_share is not None and per_share > 250:
        return _check(
            "warn",
            "premium_units",
            "Reported price_per_share is very large and may actually be a contract-level dollar quote.",
            {"reported_price_per_share": per_share, "reported_price_per_contract": per_contract, "market_reference": market},
        )
    if per_share is None and per_contract is not None:
        return _check(
            "warn",
            "premium_units",
            "Only price_per_contract is present; importer should normalize per-share premium as contract price divided by multiplier.",
            {"reported_price_per_contract": per_contract},
        )
    return _check("pass", "premium_units", "Reported premium units are present and not obviously suspicious.")


def validate_trade_against_tos_data(record: dict[str, Any], tos_payload: dict[str, Any]) -> dict[str, Any]:
    request = contract_request_from_record(record)
    data = _extract_data(tos_payload)
    contracts = _contracts_from_data(data)
    checks: list[dict[str, Any]] = []

    checks.append(
        _check(
            "pass" if request["ticker"] == data.get("ticker", request["ticker"]) else "fail",
            "ticker_match",
            "Ticker matches market-data payload." if request["ticker"] == data.get("ticker", request["ticker"]) else "Ticker differs from market-data payload.",
            {"record_ticker": request["ticker"], "payload_ticker": data.get("ticker")},
        )
    )

    legs = request.get("legs") or []
    if not legs:
        checks.append(_check("fail", "legs_present", "No supported option legs were extracted from the trade record."))

    normalized_legs: list[dict[str, Any]] = []
    for idx, leg in enumerate(legs):
        contract = _find_contract(leg, contracts, idx)
        if contract is None:
            checks.append(
                _check(
                    "fail",
                    "contract_resolved",
                    "No matching Schwab/Thinkorswim contract evidence was found for extracted leg.",
                    {"leg_index": idx, "leg": leg},
                )
            )
            normalized_legs.append({**leg, "validation_status": "unresolved"})
            continue

        checks.append(_check("pass", "contract_resolved", "Extracted leg resolved to market-data contract.", {"leg_index": idx}))
        expiry = _date_text(_contract_field(contract, "expiry", "expiration", "expiration_date"))
        strike = _as_float(_contract_field(contract, "strike", "strikePrice", "strike_price"))
        option_type = _norm_type(_contract_field(contract, "option_type", "contract_type", "putCall", "put_call"))

        checks.append(
            _check(
                "pass" if expiry == _date_text(leg.get("expiry")) else "fail",
                "expiry_match",
                "Expiry matches market-data contract." if expiry == _date_text(leg.get("expiry")) else "Expiry does not match market-data contract.",
                {"leg_index": idx, "extracted": leg.get("expiry"), "market_data": expiry},
            )
        )
        extracted_strike = _as_float(leg.get("strike"))
        checks.append(
            _check(
                "pass" if strike is not None and extracted_strike is not None and abs(strike - extracted_strike) < 0.0001 else "fail",
                "strike_match",
                "Strike matches market-data contract.",
                {"leg_index": idx, "extracted": extracted_strike, "market_data": strike},
            )
        )
        checks.append(
            _check(
                "pass" if option_type == _norm_type(leg.get("option_type")) else "fail",
                "option_type_match",
                "Option type matches market-data contract.",
                {"leg_index": idx, "extracted": leg.get("option_type"), "market_data": option_type},
            )
        )
        checks.append(_premium_unit_check(leg, contract))
        normalized_legs.append(
            {
                **leg,
                "validation_status": "resolved",
                "schwab_option_symbol": _contract_field(contract, "schwab_option_symbol", "symbol"),
                "market_data": {
                    "expiry": expiry,
                    "strike": strike,
                    "option_type": option_type,
                    "bid": _as_float(_contract_field(contract, "bid")),
                    "ask": _as_float(_contract_field(contract, "ask")),
                    "mark": _as_float(_contract_field(contract, "mark", "mid")),
                    "last": _as_float(_contract_field(contract, "last")),
                    "implied_vol": _as_float(_contract_field(contract, "implied_vol", "iv", "implied_volatility")),
                    "delta": _as_float(_contract_field(contract, "delta")),
                    "gamma": _as_float(_contract_field(contract, "gamma")),
                    "theta": _as_float(_contract_field(contract, "theta")),
                    "vega": _as_float(_contract_field(contract, "vega")),
                    "volume": _as_float(_contract_field(contract, "volume", "totalVolume")),
                    "open_interest": _as_float(_contract_field(contract, "open_interest", "openInterest")),
                },
            }
        )

    fail_count = sum(1 for item in checks if item["status"] == "fail")
    warn_count = sum(1 for item in checks if item["status"] == "warn")
    if fail_count:
        status = "rejected"
    elif warn_count:
        status = "validated_with_warnings"
    else:
        status = "validated"

    return {
        "validated_at": iso_now(),
        "trade_key": record.get("trade_key"),
        "ticker": record.get("ticker"),
        "status": status,
        "confidence": max(0.0, round(1.0 - (fail_count * 0.25) - (warn_count * 0.08), 3)),
        "checks": checks,
        "normalized_trade": {
            "trade_key": record.get("trade_key"),
            "ticker": record.get("ticker"),
            "primary_trade_date": record.get("primary_trade_date"),
            "video_release_date": record.get("video_release_date"),
            "legs": normalized_legs,
            "requested_window": request.get("requested_window"),
        },
        "warnings": [item["message"] for item in checks if item["status"] == "warn"],
        "errors": [item["message"] for item in checks if item["status"] == "fail"],
        "source_payload_summary": {
            "contracts_seen": len(contracts),
            "payload_keys": sorted(data.keys()),
        },
    }


def validate_trade_key(trade_key: str, *, tos_config_path: Path | None = None) -> dict[str, Any]:
    tos_config = load_tos_config(tos_config_path)
    store = TradeStore()
    record = store.get(trade_key)
    import_path = ROOT / tos_config["uoa_contract"]["import_dir"] / f"{trade_key}.json"
    if not import_path.exists():
        raise FileNotFoundError(f"missing Thinkorswim lifecycle/validation data: {import_path}")
    validation = validate_trade_against_tos_data(record, read_json(import_path))
    validation_dir = ROOT / tos_config["uoa_contract"]["validation_dir"]
    write_json(validation_dir / f"{trade_key}.json", validation)
    return validation


def validate_all_available(*, limit: int | None = None, tos_config_path: Path | None = None) -> dict[str, Any]:
    tos_config = load_tos_config(tos_config_path)
    import_dir = ROOT / tos_config["uoa_contract"]["import_dir"]
    paths = sorted(import_dir.glob("*.json"))
    paths = [path for path in paths if path.name != "latest_import_manifest.json"]
    if limit is not None:
        paths = paths[:limit]

    validation_dir = ROOT / tos_config["uoa_contract"]["validation_dir"]
    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    store = TradeStore()
    for path in paths:
        trade_key = path.stem
        try:
            record = store.get(trade_key)
            validation = validate_trade_against_tos_data(record, read_json(path))
            write_json(validation_dir / f"{trade_key}.json", validation)
            results.append({"trade_key": trade_key, "status": validation["status"], "confidence": validation["confidence"]})
        except Exception as exc:
            errors.append({"trade_key": trade_key, "error": str(exc)})

    manifest = {
        "validated_at": iso_now(),
        "records_seen": len(paths),
        "records_validated": len(results),
        "errors": errors,
        "status_counts": {
            status: sum(1 for item in results if item["status"] == status)
            for status in sorted({item["status"] for item in results})
        },
        "results": results,
    }
    write_json(validation_dir / "latest_validation_manifest.json", manifest)
    return manifest


@dataclass(frozen=True)
class TradeValidationGate:
    approved_statuses: frozenset[str] = frozenset({"validated", "validated_with_warnings"})

    def is_approved(self, validation: dict[str, Any]) -> bool:
        return validation.get("status") in self.approved_statuses
