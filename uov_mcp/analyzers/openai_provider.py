from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .base import AnalyzerProvider
from ..config import UovConfig


class OpenAIAnalyzer(AnalyzerProvider):
    provider_name = "openai"

    def __init__(self, config: UovConfig | None = None):
        self.config = config or UovConfig.load()
        self.model = self.config.analysis_model

    def _prompt_text(self) -> str:
        prompt_dir = self.config.path("paths", "prompt_dir")
        stages = [
            "identity_extraction.md",
            "trade_detail_extraction.md",
            "evidence_validation.md",
            "final_record_normalization.md",
        ]
        return "\n\n".join((prompt_dir / stage).read_text() for stage in stages)

    def extract_trade_record(self, manifest: dict[str, Any], transcript: list[dict[str, Any]], frames: list[Path]) -> dict[str, Any]:
        from openai import OpenAI

        client = OpenAI()
        frame_paths = [str(path.relative_to(self.config.root)) for path in frames[:20]]
        response = client.responses.create(
            model=self.model,
            input=[
                {
                    "role": "system",
                    "content": (
                        "You extract unusual-options initial trade records. "
                        "Return only valid JSON matching the requested schema. Do not include post-trade analysis."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "prompt": self._prompt_text(),
                            "manifest": manifest,
                            "transcript": transcript,
                            "frame_paths": frame_paths,
                        },
                        indent=2,
                    ),
                },
            ],
        )
        text = response.output_text
        return json.loads(text)
