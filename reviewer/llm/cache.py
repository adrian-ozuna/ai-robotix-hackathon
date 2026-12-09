"""On-disk cache of model answers, keyed by a hash of the full request.

Spec: specs/ai-robotix-hackathon-2s4.3-caching.md
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from reviewer.render.render import atomic_write

CACHE_VERSION = 1


class ResponseCache:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    @staticmethod
    def key(payload: dict) -> str:
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict | None:
        try:
            entry = json.loads(self._path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return entry if isinstance(entry, dict) and entry.get("v") == CACHE_VERSION else None

    def put(self, key: str, entry: dict) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps({"v": CACHE_VERSION, **entry}, ensure_ascii=False, indent=1))
