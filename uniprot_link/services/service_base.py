"""Shared service primitives: the TTL cache, timed SELECT execution, and the
small stateless helpers used across the SPARQL service.

Split out of :mod:`sparql_service` to keep each module within the repo's
600-line discipline (see AGENTS.md). ``SparqlService`` subclasses
:class:`ServiceBase` so every domain method keeps calling ``self._select`` /
``self._select_timed`` / ``self._count`` unchanged.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from uniprot_link.mcp.untrusted_content import (
    UntrustedText,
    enforce_untrusted_text_limits,
    fence_untrusted_text,
)
from uniprot_link.provenance import note_fetch
from uniprot_link.services import shaping as S

if TYPE_CHECKING:
    from uniprot_link.api.client import SparqlClient
    from uniprot_link.config import CacheConfigModel, SparqlEndpointConfig

# Features are fetched up to this cap (bound on one accession -- a single QLever
# plan regardless of the integer), then sliced to the caller's display `limit` in
# Python, so the truncation envelope can report the TRUE total (F4). It must exceed
# the largest entry (titin Q8WZ42 has ~1400 features), or the total is the cap itself.
_FEATURE_FETCH_CAP = 10_000
_SEQUENCE_PREVIEW = 30
_UNTRUSTED_SOURCE = "uniprot"
_SPARQL_MAX_OBJECTS = 8_388_608


def _sort_by_mnemonic(proteins: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort a (small, already-LIMITed) page by mnemonic then accession.

    Accession is the unique final tiebreak, making the order total and the page
    deterministic across identical calls (pagination stability) even when two
    entries share -- or lack -- a mnemonic.
    """
    return sorted(
        proteins,
        key=lambda p: (
            p.get("mnemonic") is None,
            p.get("mnemonic") or "",
            p.get("accession") or "",
        ),
    )


def attach_isoform_context(
    payload: dict[str, Any], requested: str, base_acc: str
) -> dict[str, Any]:
    """Annotate an entry-level payload when the caller passed a valid isoform suffix.

    Entry annotations (features/variants/diseases/go/xref/map) are reported at the
    canonical-entry level; when the request carried a real ``-N`` isoform suffix we
    echo it under ``requested_accession`` and add an ``isoform_note``, matching
    ``get_protein``'s model (F1). The caller validates the isoform exists first
    (via ``require_entry``), so this only fires for genuine isoforms. A pure case
    difference (``p05067`` -> ``P05067``) normalises silently and is not echoed.
    """
    if requested.strip().upper() != base_acc:
        payload["requested_accession"] = requested
        payload["isoform_note"] = (
            f"Annotations are reported at the canonical-entry level for {base_acc}; "
            f"the requested isoform {requested} maps to this entry."
        )
    return payload


def _window_sequence(seq: dict[str, Any]) -> dict[str, Any]:
    """Replace a full sequence string with a first/last-N preview (compact mode).

    Short sequences (<= 2*N) are returned whole; longer ones become
    ``sequence_preview`` + ``sequence_truncated: True`` and drop ``sequence``.
    """
    s = seq.get("sequence") or ""
    out = {k: v for k, v in seq.items() if k != "sequence"}
    if len(s) <= 2 * _SEQUENCE_PREVIEW:
        if "sequence" in seq:
            out["sequence"] = s
        return out
    out["sequence_preview"] = f"{s[:_SEQUENCE_PREVIEW]}...{s[-_SEQUENCE_PREVIEW:]}"
    out["sequence_truncated"] = True
    return out


def with_pagination(
    payload: dict[str, Any], total_count: int | None, has_more: bool
) -> dict[str, Any]:
    """Attach canonical ``_meta.pagination`` without altering existing keys."""
    meta = dict(payload.get("_meta") or {})
    meta["pagination"] = {
        "total_count": total_count,
        "has_more": has_more,
        "next_cursor": None,
    }
    payload["_meta"] = meta
    return payload


class _TTLCache:
    """Tiny in-process TTL cache for ``(query, format)`` -> result payloads."""

    def __init__(self, maxsize: int, ttl: int) -> None:
        self._maxsize = maxsize
        self._ttl = ttl
        self._store: dict[str, tuple[float, Any, datetime]] = {}

    def get(self, key: str) -> Any | None:
        if self._maxsize <= 0:
            return None
        item = self._store.get(key)
        if item is None:
            return None
        expires_at, value, fetched_at = item
        if expires_at < time.monotonic():
            self._store.pop(key, None)
            return None
        note_fetch(fetched_at)  # a hit keeps the time of the fetch that filled it
        return value

    def put(self, key: str, value: Any, *, fetched_at: datetime | None = None) -> None:
        if self._maxsize <= 0:
            return
        if key in self._store:
            self._store.pop(key)
        elif len(self._store) >= self._maxsize:
            self._store.pop(next(iter(self._store)), None)
        self._store[key] = (
            time.monotonic() + self._ttl,
            value,
            fetched_at or datetime.now(UTC),
        )


class ServiceBase:
    """Cache + SPARQL-execution primitives shared by the SPARQL service."""

    def __init__(
        self,
        client: SparqlClient,
        config: SparqlEndpointConfig,
        cache: CacheConfigModel | None = None,
    ) -> None:
        """Build the service around a client, endpoint and (optional) cache configuration."""
        self.client = client
        self.config = config
        self._cache = _TTLCache(
            maxsize=cache.size if cache is not None else 512,
            ttl=cache.ttl if cache is not None else 3600,
        )
        self._inflight: dict[
            tuple[str, float | None], asyncio.Task[tuple[dict[str, Any] | None, float, datetime]]
        ] = {}

    async def _execute_and_cache(
        self, cache_key: str, query: str, timeout: float | None
    ) -> tuple[dict[str, Any] | None, float, datetime]:
        result = await self.client.execute(query, result_format="json", timeout=timeout)
        fetched_at = datetime.now(UTC)
        self._cache.put(cache_key, result.json, fetched_at=fetched_at)
        return result.json, round(result.elapsed_ms, 1), fetched_at

    async def _select_timed(
        self, query: str, *, timeout: float | None = None
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        """Execute a SELECT/ASK; return (json, {elapsed_ms, cached})."""
        cache_key = f"json::{query}"
        cached: dict[str, Any] | None = self._cache.get(cache_key)
        if cached is not None:
            return cached, {"elapsed_ms": 0.0, "cached": True}

        inflight_key = (cache_key, timeout)
        inflight = self._inflight.get(inflight_key)
        if inflight is not None:
            data, elapsed_ms, fetched_at = await asyncio.shield(inflight)
            note_fetch(fetched_at)
            return data, {"elapsed_ms": elapsed_ms, "cached": True}

        task: asyncio.Task[tuple[dict[str, Any] | None, float, datetime]] = asyncio.create_task(
            self._execute_and_cache(cache_key, query, timeout)
        )
        self._inflight[inflight_key] = task

        def _cleanup(done: asyncio.Task[Any]) -> None:
            if self._inflight.get(inflight_key) is done:
                self._inflight.pop(inflight_key, None)
            if not done.cancelled():
                done.exception()

        task.add_done_callback(_cleanup)
        data, elapsed_ms, fetched_at = await asyncio.shield(task)
        note_fetch(fetched_at)
        return data, {"elapsed_ms": elapsed_ms, "cached": False}

    async def _select(self, query: str, *, timeout: float | None = None) -> dict[str, Any] | None:
        """Execute a SELECT/ASK and return its parsed JSON (cached)."""
        json_result, _ = await self._select_timed(query, timeout=timeout)
        return json_result

    async def _count(self, count_query: str) -> int | None:
        """Run a ``COUNT(... AS ?n)`` query and return the integer, or ``None``."""
        rows = S.rows(await self._select(count_query))
        return int(rows[0]["n"]) if rows and "n" in rows[0] else None

    @staticmethod
    def _fence_sparql_rows(data: list[dict[str, Any]], query_hash: str) -> list[dict[str, Any]]:
        """Fence every string cell of an arbitrary SELECT result set."""
        fenced_objects: list[UntrustedText] = []
        fenced_rows: list[dict[str, Any]] = []
        for i, row in enumerate(data):
            frow: dict[str, Any] = {}
            for var, val in row.items():
                if isinstance(val, str):
                    obj = fence_untrusted_text(
                        val,
                        source=_UNTRUSTED_SOURCE,
                        record_id=f"sparql:{query_hash}#row{i}.{var}",
                    )
                    fenced_objects.append(obj)
                    frow[var] = obj.model_dump(mode="json")
                else:
                    frow[var] = val
            fenced_rows.append(frow)
        if fenced_objects:
            enforce_untrusted_text_limits(fenced_objects, max_objects=_SPARQL_MAX_OBJECTS)
        return fenced_rows
