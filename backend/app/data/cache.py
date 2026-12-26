"""Small JSON file cache for raw API responses, to stay within provider rate limits."""

import hashlib
import json
import logging
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class JsonFileCache:
    """Stores JSON-serializable data in one file per key, with a time-to-live."""

    def __init__(
        self,
        directory: Path,
        ttl_seconds: float,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.directory = Path(directory)
        self.ttl_seconds = ttl_seconds
        self._clock = clock

    @staticmethod
    def make_key(source: str, endpoint: str, params: dict[str, Any]) -> str:
        """Build a stable key. Callers must not include secrets (e.g. API keys) in `params`."""
        payload = json.dumps(
            {"source": source, "endpoint": endpoint, "params": params},
            sort_keys=True,
            default=str,
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
        return f"{source}_{endpoint}_{digest}".lower()

    def _path(self, key: str) -> Path:
        return self.directory / f"{key}.json"

    def get(self, key: str) -> Any | None:
        """Return cached data, or None if missing, expired, or unreadable."""
        path = self._path(key)
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            logger.warning("Ignoring unreadable cache file %s", path.name)
            return None

        stored_at = entry.get("stored_at") if isinstance(entry, dict) else None
        if not isinstance(stored_at, int | float) or "data" not in entry:
            logger.warning("Ignoring malformed cache file %s", path.name)
            return None
        if self._clock() - stored_at > self.ttl_seconds:
            return None
        return entry["data"]

    def set(self, key: str, data: Any) -> None:
        """Write data atomically so a crash never leaves a half-written cache file."""
        self.directory.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"stored_at": self._clock(), "data": data}, handle)
            os.replace(tmp_name, self._path(key))
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
