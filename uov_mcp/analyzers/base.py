from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class AnalyzerProvider(ABC):
    provider_name: str
    model: str

    @abstractmethod
    def extract_trade_record(self, manifest: dict[str, Any], transcript: list[dict[str, Any]], frames: list[Path]) -> dict[str, Any]:
        raise NotImplementedError
