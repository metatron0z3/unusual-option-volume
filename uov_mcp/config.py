from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = ROOT / "config" / "uoa.json"


def load_project_env(root: Path = ROOT) -> None:
    env_path = root / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def yt_dlp_auth_options(config: "UovConfig") -> dict[str, Any]:
    youtube = config.raw.get("youtube", {})
    opts: dict[str, Any] = {}
    cookiefile = os.environ.get("YTDLP_COOKIEFILE") or youtube.get("cookiefile")
    cookies_from_browser = os.environ.get("YTDLP_COOKIES_FROM_BROWSER") or youtube.get("cookies_from_browser")
    if cookiefile:
        cookie_path = Path(str(cookiefile))
        opts["cookiefile"] = str(cookie_path if cookie_path.is_absolute() else config.root / cookie_path)
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (str(cookies_from_browser),)
    return opts


@dataclass(frozen=True)
class UovConfig:
    raw: dict[str, Any]
    root: Path = ROOT

    @classmethod
    def load(cls, path: Path | None = None) -> "UovConfig":
        load_project_env()
        config_path = path or DEFAULT_CONFIG_PATH
        payload = json.loads(config_path.read_text())
        return cls(payload)

    def path(self, section: str, name: str) -> Path:
        value = self.raw[section][name]
        path = Path(value)
        return path if path.is_absolute() else self.root / path

    @property
    def frame_interval_seconds(self) -> int:
        return int(self.raw["frames"]["interval_seconds"])

    @property
    def prompt_version(self) -> str:
        return str(self.raw["analysis"]["prompt_version"])

    @property
    def analysis_provider(self) -> str:
        return str(self.raw["analysis"]["provider"])

    @property
    def analysis_model(self) -> str:
        return str(self.raw["analysis"]["model"])

    @property
    def chart_windows(self) -> dict[str, int]:
        return {key: int(value) for key, value in self.raw["charts"]["windows"].items()}
