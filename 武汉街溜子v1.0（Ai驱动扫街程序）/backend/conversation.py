"""Lightweight in-memory conversation store for multi-turn queries."""
from __future__ import annotations

from collections import OrderedDict
from typing import Dict, Optional


class ConversationMemory:
    """Round-robin memory keyed by session identifier."""

    def __init__(self, limit: int = 10) -> None:
        self.limit = max(limit, 1)
        self._store: "OrderedDict[str, Dict[str, object]]" = OrderedDict()

    def remember(self, session_id: str, payload: Dict[str, object]) -> None:
        if not session_id:
            return
        if session_id in self._store:
            self._store.move_to_end(session_id)
        self._store[session_id] = payload
        while len(self._store) > self.limit:
            self._store.popitem(last=False)

    def recall(self, session_id: Optional[str]) -> Dict[str, object]:
        if not session_id:
            return {}
        payload = self._store.get(session_id, {})
        if payload:
            # Keep most recently used at the end
            self._store.move_to_end(session_id)
        return dict(payload)

    def clear(self, session_id: Optional[str]) -> None:
        if session_id and session_id in self._store:
            self._store.pop(session_id, None)
