"""Minimal cache provider (MCP) for bus route queries."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, Optional, Tuple


@dataclass
class CacheEntry:
    value: dict
    expires_at: float


class MCPRouteCache:
    """Simple TTL-based cache with an entry limit."""

    def __init__(self, ttl_seconds: int = 3600, max_entries: int = 128) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._store: Dict[Tuple[str, str], CacheEntry] = {}

    def _evict_if_needed(self) -> None:
        """Remove expired entries and trim cache size."""
        now = time.time()
        expired_keys = [key for key, entry in self._store.items() if entry.expires_at <= now]
        for key in expired_keys:
            self._store.pop(key, None)

        if len(self._store) <= self.max_entries:
            return

        # Drop entries with the soonest expiry first to respect memory limits.
        ordered_keys = sorted(self._store.items(), key=lambda item: item[1].expires_at)
        while len(self._store) > self.max_entries and ordered_keys:
            key, _ = ordered_keys.pop(0)
            self._store.pop(key, None)

    def get(self, origin: str, destination: str) -> Optional[dict]:
        """Return cached route if present and fresh."""
        self._evict_if_needed()
        key = (origin.lower(), destination.lower())
        entry = self._store.get(key)
        if entry is None:
            return None
        if entry.expires_at <= time.time():
            self._store.pop(key, None)
            return None
        return entry.value

    def set(self, origin: str, destination: str, value: dict) -> None:
        """Store a route payload in the cache."""
        self._evict_if_needed()
        key = (origin.lower(), destination.lower())
        expires_at = time.time() + max(self.ttl_seconds, 0)
        self._store[key] = CacheEntry(value=value, expires_at=expires_at)
