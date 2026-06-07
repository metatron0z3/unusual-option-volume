from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import UovConfig
from .jsonio import read_json, write_json
from .schema import validate_trade_record


class TradeStore:
    def __init__(self, config: UovConfig | None = None):
        self.config = config or UovConfig.load()
        self.records_dir = self.config.path("paths", "records_dir")

    def record_path(self, trade_key: str) -> Path:
        return self.records_dir / f"{trade_key}.json"

    def save(self, record: dict[str, Any]) -> Path:
        errors = validate_trade_record(record)
        if errors:
            raise ValueError("; ".join(errors))
        return write_json(self.record_path(record["trade_key"]), record)

    def get(self, trade_key: str) -> dict[str, Any]:
        return read_json(self.record_path(trade_key))

    def list_keys(self) -> list[str]:
        return sorted(path.stem for path in self.records_dir.glob("*.json"))

    def list_records(self) -> list[dict[str, Any]]:
        return [self.get(key) for key in self.list_keys()]
