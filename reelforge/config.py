from __future__ import annotations

import copy
import os
import threading
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
ASSETS = ROOT / "assets"
CONFIG_PATH = ROOT / "config.yaml"

for d in (DATA, OUTPUT, ASSETS / "music", DATA / "cache"):
    d.mkdir(parents=True, exist_ok=True)

load_dotenv(ROOT / ".env")

_lock = threading.Lock()


def load() -> dict:
    with _lock, open(CONFIG_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def save(cfg: dict) -> None:
    with _lock, open(CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False, allow_unicode=True)


def update(patch: dict) -> dict:
    """Deep-merge a partial config (from the dashboard) into config.yaml."""
    cfg = load()

    def merge(dst, src):
        for k, v in src.items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                merge(dst[k], v)
            else:
                dst[k] = v

    merged = copy.deepcopy(cfg)
    merge(merged, patch)
    save(merged)
    return merged


def env(name: str) -> str | None:
    v = os.environ.get(name, "").strip()
    return v or None
