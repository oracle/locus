# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""HTTP API checkpoint backend for Locus.

This backend stores checkpoints via HTTP API, enabling:
- Centralized storage for distributed agents
- Integration with external persistence services
- Cloud-based checkpoint storage

Requires httpx for async HTTP requests.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Self
from urllib.parse import quote
from uuid import uuid4

from locus.core.loop_bound import loop_bound_async
from locus.memory.backends._redact import url_without_credentials
from locus.memory.checkpointer import (
    BaseCheckpointer,
    has_dot_segment,
    require_checkpoint_id,
    require_thread_id,
)
from locus.memory.expiry import EXPIRES_AT_KEY, is_expired
from locus.memory.scope import StoredThreadId


if TYPE_CHECKING:
    from locus.core.state import AgentState
    from locus.memory.encryption import EncryptedSerializer
    from locus.memory.scope import CheckpointScope


def _live_ids(entries: list[dict[str, Any]], limit: int) -> list[str]:
    """The ids of the listed checkpoints whose ``expires_at`` (when the service reports one) has not passed."""
    now = datetime.now(UTC)
    live = [cp for cp in entries if not is_expired(cp.get(EXPIRES_AT_KEY), now)]
    return [cp["checkpoint_id"] for cp in live[:limit]]


def _encode_path_segment(value: str) -> str:
    """Percent-encode a value so it is one URL path segment.

    ``safe=""`` encodes ``/``, ``?`` and ``#``, so the value cannot add a
    path part, a query or a fragment. Dots are not encoded by any URL
    encoding; :func:`_thread_segment` and :func:`_checkpoint_segment`
    refuse the ids that are, or contain, a ``.`` or ``..`` part.
    """
    return quote(str(value), safe="")


def _thread_segment(thread_key: str) -> str:
    """A thread id as one path segment of a request; refused when it reads as a path.

    An empty id would address the collection of threads, and a ``.`` or
    ``..`` part is resolved by HTTP clients, proxies and servers before
    the service sees the path. Both the id the caller named and the form
    it is stored under are checked, and nothing is sent for either.
    """
    require_thread_id(thread_key)
    named = thread_key.thread_id if isinstance(thread_key, StoredThreadId) else thread_key
    if has_dot_segment(named) or has_dot_segment(thread_key):
        raise ValueError(f"thread id must not have a '.' or '..' path part: {named!r}")
    return _encode_path_segment(thread_key)


def _checkpoint_segment(checkpoint_id: str) -> str:
    """A checkpoint id as one path segment of a request; refused when it reads as a path."""
    require_checkpoint_id(checkpoint_id)
    if has_dot_segment(checkpoint_id):
        raise ValueError(f"checkpoint id must not have a '.' or '..' path part: {checkpoint_id!r}")
    return _encode_path_segment(checkpoint_id)


class HTTPCheckpointer(BaseCheckpointer):
    """
    HTTP API-based checkpointer for remote storage.

    Stores checkpoints via HTTP API calls, suitable for distributed
    systems or cloud-based storage backends.

    The API is expected to implement the following endpoints:
    - POST /threads/{thread_id}/checkpoints - Create checkpoint
    - GET /threads/{thread_id}/checkpoints/{checkpoint_id} - Get checkpoint
    - GET /threads/{thread_id}/checkpoints - List checkpoints
    - DELETE /threads/{thread_id}/checkpoints/{checkpoint_id} - Delete checkpoint

    Args:
        base_url: Base URL of the checkpoint API
        headers: Additional headers to include in requests
        auth: Authentication tuple (username, password) for basic auth
        timeout: Request timeout in seconds

    Example:
        ```python
        checkpointer = HTTPCheckpointer(
            base_url="https://api.example.com/v1",
            headers={"Authorization": "Bearer token"},
        )

        # Save state
        checkpoint_id = await checkpointer.save(state, "thread-1")

        # Load state
        restored = await checkpointer.load("thread-1")
        ```
    """

    def __init__(
        self,
        base_url: str,
        headers: dict[str, str] | None = None,
        auth: tuple[str, str] | None = None,
        timeout: float = 30.0,
        *,
        ttl: float | timedelta | None = None,
        encryption: EncryptedSerializer | None = None,
        scope: CheckpointScope | None = None,
    ):
        """
        Args:
            base_url: The service's base URL.
            headers: Headers sent with every request.
            auth: Basic-auth credentials.
            timeout: Request timeout in seconds.
            ttl: How long a checkpoint stays loadable (seconds or a
                ``timedelta``): sent as ``expires_at`` in the saved
                document and honoured on load; the service decides whether
                to delete (``expire()`` is not available over HTTP).
            encryption: Seals the state before it is sent
                (:class:`~locus.memory.encryption.EncryptedSerializer`).
            scope: The application and user the threads belong to
                (:class:`~locus.memory.scope.CheckpointScope`), a prefix of
                the thread id in the request path.
        """
        self.base_url = base_url.rstrip("/")
        self.headers = headers or {}
        self.auth = auth
        self.timeout = timeout
        self._configure(ttl=ttl, encryption=encryption, scope=scope)
        self._client: Any = None

    async def _get_client(self) -> Any:
        """Get or create the HTTP client."""

        async def build() -> Any:
            try:
                import httpx  # noqa: PLC0415
            except ImportError as e:
                raise ImportError(
                    "httpx is required for HTTPCheckpointer. Install it with: pip install httpx"
                ) from e

            return httpx.AsyncClient(
                base_url=self.base_url,
                headers=self.headers,
                auth=self.auth,
                timeout=self.timeout,
            )

        # Bound to the loop that built it — see locus.core.loop_bound.
        self._client = await loop_bound_async(self, "_client", build)
        return self._client

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def save(
        self,
        state: AgentState,
        thread_id: str,
        checkpoint_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """
        Save agent state via HTTP POST.

        Args:
            state: Current agent state
            thread_id: Thread identifier
            checkpoint_id: Optional specific checkpoint ID
            metadata: Optional metadata for querying/filtering checkpoints

        Returns:
            Checkpoint ID for the saved state

        Raises:
            HTTPError: If the request fails
        """
        checkpoint_id = checkpoint_id or uuid4().hex
        key = self._scoped(thread_id)
        thread = _thread_segment(key)

        client = await self._get_client()

        now = datetime.now(UTC)
        expires_at = self._expires_at(now)
        payload = {
            "checkpoint_id": checkpoint_id,
            "thread_id": key,
            "created_at": now.isoformat(),
            "state": self._encode_state(state, key, checkpoint_id),
            "metadata": metadata or {},
        }
        if expires_at is not None:
            payload[EXPIRES_AT_KEY] = expires_at.isoformat()

        response = await client.post(
            f"/threads/{thread}/checkpoints",
            json=payload,
        )
        response.raise_for_status()

        # Extract checkpoint_id from response if provided
        result: dict[str, Any] = response.json()
        returned_id: str = result.get("checkpoint_id", checkpoint_id)
        return returned_id

    async def load(
        self,
        thread_id: str,
        checkpoint_id: str | None = None,
    ) -> AgentState | None:
        """
        Load agent state via HTTP GET.

        Args:
            thread_id: Thread identifier
            checkpoint_id: Specific checkpoint ID (latest if None)

        Returns:
            Restored AgentState or None if not found
        """
        key = self._scoped(thread_id)
        thread = _thread_segment(key)
        client = await self._get_client()

        if checkpoint_id is None:
            # Get latest checkpoint
            checkpoints = await self.list_checkpoints(thread_id, limit=1)
            if not checkpoints:
                return None
            checkpoint_id = checkpoints[0]
        checkpoint = _checkpoint_segment(checkpoint_id)

        try:
            response = await client.get(
                f"/threads/{thread}/checkpoints/{checkpoint}",
            )
            response.raise_for_status()
        except Exception:  # noqa: BLE001 — missing/unreachable == absent by design
            return None

        data = response.json()
        if is_expired(data.get(EXPIRES_AT_KEY)):
            return None

        # Handle both wrapped and unwrapped state formats
        state_data = data.get("state", data)
        return self._decode_state(state_data, key, checkpoint_id)

    async def list_checkpoints(
        self,
        thread_id: str,
        limit: int = 10,
    ) -> list[str]:
        """
        List available checkpoints via HTTP GET.

        Args:
            thread_id: Thread identifier
            limit: Maximum number to return

        Returns:
            List of checkpoint IDs, newest first
        """
        thread = _thread_segment(self._scoped(thread_id))
        client = await self._get_client()

        try:
            response = await client.get(
                f"/threads/{thread}/checkpoints",
                params={"limit": limit},
            )
            response.raise_for_status()
        except Exception:  # noqa: BLE001 — unreachable == empty by design
            return []

        data = response.json()

        # Handle various response formats
        if isinstance(data, list):
            # Direct list of checkpoints
            if data and isinstance(data[0], str):
                return data[:limit]
            if data and isinstance(data[0], dict):
                return _live_ids(data, limit)
        elif isinstance(data, dict):
            # Wrapped response
            checkpoints = data.get("checkpoints", data.get("data", []))
            if checkpoints and isinstance(checkpoints[0], str):
                truncated: list[str] = checkpoints[:limit]
                return truncated
            if checkpoints and isinstance(checkpoints[0], dict):
                return _live_ids(checkpoints, limit)

        return []

    async def delete(
        self,
        thread_id: str,
        checkpoint_id: str | None = None,
    ) -> bool:
        """
        Delete checkpoint(s) via HTTP DELETE.

        Args:
            thread_id: Thread identifier
            checkpoint_id: Specific checkpoint to delete (all if None)

        Returns:
            True if deletion was successful
        """
        # Built before anything is sent: an id that is refused raises, it is
        # not reported as a delete that found nothing.
        path = f"/threads/{_thread_segment(self._scoped(thread_id))}/checkpoints"
        if checkpoint_id is not None:
            path = f"{path}/{_checkpoint_segment(checkpoint_id)}"
        client = await self._get_client()

        try:
            # Without a checkpoint id the path is the thread's collection: all of them.
            response = await client.delete(path)
            response.raise_for_status()
            return True
        except Exception:  # noqa: BLE001 — delete is idempotent; report boolean result
            return False

    async def health_check(self) -> bool:
        """
        Check if the API is reachable.

        Returns:
            True if the API responds successfully
        """
        client = await self._get_client()

        try:
            response = await client.get("/health")
            ok: bool = response.status_code < 400
            return ok
        except Exception:  # noqa: BLE001 — health check is a boolean probe
            return False

    def __repr__(self) -> str:
        # A base URL may carry ``user:password@``; that part is never shown.
        return f"HTTPCheckpointer(base_url={url_without_credentials(self.base_url)!r})"

    async def __aenter__(self) -> Self:
        """Enter async context manager."""
        await self._get_client()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Exit async context manager."""
        await self.close()
