"""Regression tests for shielded singleflight, TTL cache overwrite, shutdown, and pagination."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.conftest import make_select_json
from uniprot_link.api.client import SparqlResult
from uniprot_link.app import create_app, lifespan
from uniprot_link.config import SparqlEndpointConfig
from uniprot_link.mcp import service_adapters
from uniprot_link.mcp.facade import create_uniprot_mcp
from uniprot_link.services.service_base import ServiceBase, _TTLCache


def test_ttl_cache_overwrite_existing_key_at_capacity_does_not_evict_other_key() -> None:
    cache = _TTLCache(maxsize=2, ttl=60)
    cache.put("a", 1)
    cache.put("b", 2)
    cache.put("b", 20)

    assert cache.get("a") == 1
    assert cache.get("b") == 20


async def test_select_timed_shielded_singleflight_survives_leader_cancel() -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    class _FakeClient:
        async def execute(self, query: str, **kwargs: Any) -> SparqlResult:
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return SparqlResult(
                format="json",
                content_type="application/sparql-results+json",
                text="{}",
                status_code=200,
                elapsed_ms=5.0,
                json={"head": {"vars": []}, "results": {"bindings": []}},
            )

    svc = ServiceBase(_FakeClient(), SparqlEndpointConfig())  # type: ignore[arg-type]
    caller_a = asyncio.create_task(svc._select_timed("SELECT 1"))
    await started.wait()
    caller_b = asyncio.create_task(svc._select_timed("SELECT 1"))
    await asyncio.sleep(0)

    caller_a.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller_a

    release.set()
    data, meta = await caller_b
    assert data == {"head": {"vars": []}, "results": {"bindings": []}}
    assert meta["cached"] is True
    assert calls == 1
    assert not svc._inflight


async def test_select_timed_consumes_exception_when_cancelled_and_does_not_poison_cache() -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    attempts = 0
    loop = asyncio.get_running_loop()
    unhandled: list[dict[str, object]] = []
    prev_handler = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, ctx: unhandled.append(ctx))

    class _FlakyClient:
        async def execute(self, query: str, **kwargs: Any) -> SparqlResult:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                started.set()
                await release.wait()
                raise RuntimeError("boom")
            return SparqlResult(
                format="json",
                content_type="application/sparql-results+json",
                text="{}",
                status_code=200,
                elapsed_ms=1.0,
                json={"ok": True},
            )

    svc = ServiceBase(_FlakyClient(), SparqlEndpointConfig())  # type: ignore[arg-type]
    try:
        caller = asyncio.create_task(svc._select_timed("SELECT 2"))
        await started.wait()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller

        inflight = next(iter(svc._inflight.values()))
        release.set()
        await asyncio.wait([inflight])
        await asyncio.sleep(0)

        assert not svc._inflight
        assert not any("never retrieved" in str(ctx.get("message", "")) for ctx in unhandled)
        data, meta = await svc._select_timed("SELECT 2")
        assert data == {"ok": True}
        assert meta["cached"] is False
    finally:
        loop.set_exception_handler(prev_handler)


async def test_select_timed_singleflight_isolates_distinct_timeouts() -> None:
    short_started = asyncio.Event()
    long_started = asyncio.Event()
    release_short = asyncio.Event()
    release_long = asyncio.Event()
    seen_timeouts: list[float | None] = []

    class _TimeoutSensitiveClient:
        async def execute(
            self, query: str, *, timeout: float | None = None, **kwargs: Any
        ) -> SparqlResult:
            seen_timeouts.append(timeout)
            if timeout == 1.0:
                short_started.set()
                await release_short.wait()
                raise TimeoutError("short timeout expired")
            long_started.set()
            await release_long.wait()
            return SparqlResult(
                format="json",
                content_type="application/sparql-results+json",
                text="{}",
                status_code=200,
                elapsed_ms=10.0,
                json={"ok": True},
            )

    svc = ServiceBase(_TimeoutSensitiveClient(), SparqlEndpointConfig())  # type: ignore[arg-type]
    short_caller = asyncio.create_task(svc._select_timed("SELECT 3", timeout=1.0))
    await short_started.wait()
    long_caller = asyncio.create_task(svc._select_timed("SELECT 3", timeout=30.0))
    await long_started.wait()

    release_short.set()
    with pytest.raises(TimeoutError):
        await short_caller

    release_long.set()
    data, meta = await long_caller
    assert data == {"ok": True}
    assert meta["cached"] is False
    assert seen_timeouts == [1.0, 30.0]
    assert not svc._inflight


async def test_app_lifespan_closes_sparql_client_and_clears_singleton() -> None:
    fake_client = MagicMock()
    fake_client.aclose = AsyncMock()
    fake_service = MagicMock(client=fake_client)
    service_adapters.set_sparql_service(fake_service)
    try:
        app = create_app()
        async with lifespan(app):
            assert service_adapters._service is fake_service
        fake_client.aclose.assert_awaited_once()
        assert service_adapters._service is None
    finally:
        service_adapters.set_sparql_service(None)


async def test_paged_tools_emit_canonical_meta_pagination(service_factory: Any) -> None:
    protein_row = {
        "protein": "http://purl.uniprot.org/uniprot/P05067",
        "mnemonic": "A4_HUMAN",
        "reviewed": True,
        "fullName": "APP",
        "gene": "APP",
        "taxon": "http://purl.uniprot.org/taxonomy/9606",
        "scientificName": "Homo sapiens",
        "n": 10,
    }
    feature_rows = [
        {
            "type": "http://purl.uniprot.org/core/Domain_Annotation",
            "begin": i,
            "end": i + 5,
            "comment": f"Domain {i}",
        }
        for i in range(4)
    ]
    routes = [
        ("COUNT", make_select_json(["n"], [{"n": 10}])),
        ("up:annotation", make_select_json(list(feature_rows[0]), feature_rows)),
        ("", make_select_json(list(protein_row), [protein_row])),
    ]
    service_adapters.set_sparql_service(service_factory(routes))
    try:
        mcp = create_uniprot_mcp()
        found = await mcp.call_tool("find_proteins", {"gene_symbol": "APP", "limit": 1})
        sc = found.structured_content
        assert sc["success"] is True
        assert sc["result"]["count"] == 1
        assert sc["_meta"]["pagination"] == {
            "total_count": 10,
            "has_more": True,
            "next_cursor": None,
        }

        feats = await mcp.call_tool("get_protein_features", {"accession": "P05067", "limit": 2})
        fsc = feats.structured_content
        assert fsc["success"] is True
        assert fsc["result"]["count"] == 2
        assert fsc["_meta"]["pagination"] == {
            "total_count": 4,
            "has_more": True,
            "next_cursor": None,
        }
    finally:
        service_adapters.set_sparql_service(None)
