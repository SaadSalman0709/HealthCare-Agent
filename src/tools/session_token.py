"""
src/tools/session_token.py
──────────────────────────────────────────────────────────────────────────────
Zero-Trust Session Token Utility
──────────────────────────────────────────────────────────────────────────────
Implements a single-use UUID session token registry that satisfies the
zero-trust execution sandbox requirement:

  • A fresh token is generated at the start of each graph node.
  • The token is validated before any tool call is made within that node.
  • The token is immediately invalidated after first use.
  • All tokens are cleaned up when the node completes (or on TTL expiry).

Design principles
  • No persistent storage — tokens live only in memory for the session.
  • Thread-safe: uses a threading.Lock around all registry mutations.
  • Tokens cannot be replayed — re-use raises TokenReplayError.
  • Expired tokens raise TokenExpiredError.
──────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

# ── Default TTL (seconds) — overridden by config / env ────────────────────────
DEFAULT_TTL_SECONDS: int = 300


# ── Exceptions ────────────────────────────────────────────────────────────────

class SessionTokenError(Exception):
    """Base class for all session-token related errors."""


class TokenNotFoundError(SessionTokenError):
    """Raised when a token is not present in the registry."""


class TokenReplayError(SessionTokenError):
    """Raised when a single-use token is submitted a second time."""


class TokenExpiredError(SessionTokenError):
    """Raised when a token has exceeded its TTL."""


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass
class _TokenRecord:
    """Internal record for a single session token."""
    token_id: str
    node_name: str
    created_at: float = field(default_factory=time.monotonic)
    ttl_seconds: int = DEFAULT_TTL_SECONDS
    used: bool = False
    revoked: bool = False

    @property
    def is_expired(self) -> bool:
        return (time.monotonic() - self.created_at) > self.ttl_seconds

    @property
    def is_valid(self) -> bool:
        return not self.used and not self.revoked and not self.is_expired


# ── Singleton token manager ───────────────────────────────────────────────────

class SessionTokenManager:
    """
    Thread-safe, in-memory registry for single-use session tokens.

    Usage (within a graph node):

        manager = SessionTokenManager.instance()
        token = manager.issue(node_name="node_intake")
        try:
            manager.consume(token)          # validates + marks used
            # ... perform tool call ...
        finally:
            manager.cleanup_node("node_intake")
    """

    _instance: Optional["SessionTokenManager"] = None
    _lock: threading.Lock = threading.Lock()

    def __init__(self) -> None:
        self._registry: dict[str, _TokenRecord] = {}
        self._registry_lock = threading.Lock()

    @classmethod
    def instance(cls) -> "SessionTokenManager":
        """Return the process-wide singleton instance."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    # ── Public API ────────────────────────────────────────────────────────────

    def issue(self, node_name: str, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> str:
        """
        Generate and register a fresh single-use token for *node_name*.

        Returns
        -------
        str
            The raw token string (UUID v4 hex).
        """
        token_id = uuid.uuid4().hex
        record = _TokenRecord(
            token_id=token_id,
            node_name=node_name,
            ttl_seconds=ttl_seconds,
        )
        with self._registry_lock:
            self._registry[token_id] = record

        logger.debug(
            "SessionToken issued | node=%s token=%s ttl=%ds",
            node_name, token_id[:8] + "…", ttl_seconds,
        )
        return token_id

    def consume(self, token_id: str) -> _TokenRecord:
        """
        Validate and consume (single-use) the given token.

        Raises
        ------
        TokenNotFoundError   — token was never issued or already cleaned up.
        TokenReplayError     — token was already used.
        TokenExpiredError    — token has exceeded its TTL.

        Returns
        -------
        _TokenRecord  (for audit / logging purposes)
        """
        with self._registry_lock:
            record = self._registry.get(token_id)
            if record is None:
                raise TokenNotFoundError(f"Token not found: {token_id[:8]}…")
            if record.used:
                raise TokenReplayError(
                    f"Replay attack detected — token already consumed: {token_id[:8]}…"
                )
            if record.revoked:
                raise TokenReplayError(
                    f"Token has been explicitly revoked: {token_id[:8]}…"
                )
            if record.is_expired:
                # Remove expired token and raise
                del self._registry[token_id]
                raise TokenExpiredError(
                    f"Token expired after {record.ttl_seconds}s: {token_id[:8]}…"
                )
            # Mark as consumed — single use enforced
            record.used = True

        logger.debug(
            "SessionToken consumed | node=%s token=%s",
            record.node_name, token_id[:8] + "…",
        )
        return record

    def revoke(self, token_id: str) -> None:
        """Explicitly revoke a token without consuming it."""
        with self._registry_lock:
            if token_id in self._registry:
                self._registry[token_id].revoked = True
                logger.debug("SessionToken revoked: %s…", token_id[:8])

    def cleanup_node(self, node_name: str) -> int:
        """
        Remove all tokens (used, revoked, or expired) associated with *node_name*.

        Returns
        -------
        int  — number of tokens cleaned up.
        """
        removed = 0
        with self._registry_lock:
            to_delete = [
                tid for tid, rec in self._registry.items()
                if rec.node_name == node_name and (rec.used or rec.revoked or rec.is_expired)
            ]
            for tid in to_delete:
                del self._registry[tid]
                removed += 1

        if removed:
            logger.debug(
                "SessionToken cleanup | node=%s removed=%d", node_name, removed
            )
        return removed

    def cleanup_all_expired(self) -> int:
        """Sweep the entire registry and remove all expired tokens."""
        removed = 0
        with self._registry_lock:
            expired = [tid for tid, rec in self._registry.items() if rec.is_expired]
            for tid in expired:
                del self._registry[tid]
                removed += 1
        return removed

    @property
    def active_count(self) -> int:
        """Number of currently valid (unused, not revoked, not expired) tokens."""
        with self._registry_lock:
            return sum(1 for rec in self._registry.values() if rec.is_valid)


# ── Convenience module-level functions (ADK tool-compatible) ──────────────────

def generate_session_token(node_name: str, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> str:
    """
    Issue a single-use session token for the given node.

    This function is safe to call as an ADK FunctionTool.

    Parameters
    ----------
    node_name : str
        Name of the graph node requesting the token.
    ttl_seconds : int
        Token lifetime in seconds (default: 300).

    Returns
    -------
    str
        Raw UUID token string.
    """
    return SessionTokenManager.instance().issue(node_name, ttl_seconds=ttl_seconds)


def validate_session_token(token_id: str) -> dict:
    """
    Validate and consume a single-use session token.

    Parameters
    ----------
    token_id : str
        The token string returned by generate_session_token().

    Returns
    -------
    dict
        ``{"valid": True, "node_name": str}`` on success.
        ``{"valid": False, "error": str}`` on failure.
    """
    try:
        record = SessionTokenManager.instance().consume(token_id)
        return {"valid": True, "node_name": record.node_name}
    except SessionTokenError as exc:
        logger.warning("Token validation failed: %s", exc)
        return {"valid": False, "error": str(exc)}


def revoke_session_token(token_id: str) -> dict:
    """
    Explicitly revoke a session token before it is consumed.

    Parameters
    ----------
    token_id : str
        The token string to revoke.

    Returns
    -------
    dict
        ``{"revoked": True}``
    """
    SessionTokenManager.instance().revoke(token_id)
    return {"revoked": True}
