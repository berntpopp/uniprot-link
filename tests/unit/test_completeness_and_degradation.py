"""Regressions: incomplete results must say so; optional queries must not fail a page."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
import respx

from tests.conftest import FakeSparqlClient, make_select_json
from uniprot_link.api.client import SparqlClient, SparqlResult
from uniprot_link.config import CacheConfigModel, SparqlEndpointConfig
from uniprot_link.exceptions import QueryTimeoutError, ServiceUnavailableError
from uniprot_link.mcp import service_adapters
from uniprot_link.services import queries as Q
from uniprot_link.services.sparql_service import SparqlService

ENDPOINT = "https://sparql.uniprot.org/sparql"
_CORE = "http://purl.uniprot.org/core/"


def _json_result(body: dict[str, Any] | None, *, text: str = "{}", fmt: str = "json") -> Any:
    return SparqlResult(
        format=fmt, content_type="x", text=text, status_code=200, elapsed_ms=1.0, json=body
    )


def _service(client: Any, **config: Any) -> SparqlService:
    return SparqlService(client, SparqlEndpointConfig(timeout=5, max_retries=0, **config))


def _proteins(count: int, *, reviewed: bool, prefix: str = "P") -> dict[str, Any]:
    return make_select_json(
        ["protein", "mnemonic", "reviewed"],
        [
            {
                "protein": f"http://purl.uniprot.org/uniprot/{prefix}{i:05d}",
                "mnemonic": f"M{i:05d}_HUMAN",
                "reviewed": reviewed,
            }
            for i in range(count)
        ],
    )


class _FindClient:
    """Routes the find_proteins legs by review status and COUNT."""

    def __init__(self, *, reviewed_total: int, fail: str, error: Exception) -> None:
        self.reviewed_total, self.fail, self.error = reviewed_total, fail, error

    async def execute(self, query: str, **_kw: Any) -> SparqlResult:
        count = "COUNT(" in query
        reviewed = "up:reviewed true" in query
        unreviewed = "up:reviewed false" in query
        leg = "grand" if count and not reviewed else "unreviewed" if unreviewed else "reviewed"
        if leg == self.fail:
            raise self.error
        if count:
            return _json_result(make_select_json(["n"], [{"n": self.reviewed_total}]))
        if unreviewed:
            return _json_result(_proteins(5, reviewed=False, prefix="Q"))
        return _json_result(_proteins(5, reviewed=True))


async def test_unused_unreviewed_leg_cannot_fail_a_filled_page() -> None:
    client = _FindClient(reviewed_total=9, fail="unreviewed", error=QueryTimeoutError())
    out = await _service(client).find_proteins(gene="BRCA1", limit=5)
    assert out["count"] == 5
    assert out["reviewed_count"] == 9


async def test_failed_grand_count_keeps_the_completed_page() -> None:
    client = _FindClient(reviewed_total=9, fail="grand", error=ServiceUnavailableError())
    out = await _service(client).find_proteins(gene="BRCA1", limit=5)
    assert out["count"] == 5
    assert out["_meta"]["pagination"]["total_count"] is None
    assert out["_meta"]["pagination"]["has_more"] is True


async def test_unused_unreviewed_leg_does_not_delay_a_filled_page() -> None:
    class _Slow(_FindClient):
        async def execute(self, query: str, **kw: Any) -> SparqlResult:
            if "up:reviewed false" in query:
                await asyncio.sleep(30)
            return await super().execute(query, **kw)

    client = _Slow(reviewed_total=9, fail="none", error=QueryTimeoutError())
    async with asyncio.timeout(5):
        out = await _service(client).find_proteins(gene="BRCA1", limit=5)
    assert out["count"] == 5


async def test_reviewed_hint_past_page_one_counts_the_page() -> None:
    client = _FindClient(reviewed_total=3, fail="none", error=QueryTimeoutError())
    out = await _service(client).find_proteins(gene="BRCA1", limit=5, offset=5)
    assert out["reviewed_count"] == 3
    assert out["reviewed_hint"].startswith("0 of the returned entries")


def test_taxon_scan_ranks_exact_names_before_the_limit() -> None:
    query = Q.resolve_taxon_by_name("Streptococcus")
    order = query[query.index("ORDER BY") : query.index("LIMIT")]
    assert 'DESC(LCASE(?scientificName) = LCASE("Streptococcus"))' in order
    assert order.index("DESC(") < order.index("STRLEN(")


async def test_feature_total_is_not_the_fetch_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    limits: list[int] = []

    class _Client(FakeSparqlClient):
        async def execute(self, query: str, **kw: Any) -> SparqlResult:
            if "faldo" in query and "LIMIT" in query:
                limits.append(int(query.rsplit("LIMIT", 1)[1]))
            return await super().execute(query, **kw)

    svc = _service(_Client([("faldo", make_select_json(["type"], []))]))

    async def _exists(_accession: str) -> None:
        return None

    monkeypatch.setattr(svc, "require_entry", _exists)
    await svc.get_features("Q8WZ42", limit=1000)
    assert limits and min(limits) > 1388  # titin's live feature count


async def test_cross_references_at_the_row_cap_report_has_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert Q.XREF_ROW_CAP > 3974  # P0DTD1's live row count
    assert f"LIMIT {Q.XREF_ROW_CAP}" in Q.protein_cross_references("P0DTD1")
    monkeypatch.setattr(Q, "XREF_ROW_CAP", 3)
    rows = [
        {
            "db": "http://purl.uniprot.org/database/PDB",
            "database": "PDB",
            "xref": f"http://rdf.wwpdb.org/pdb/{i}ABC",
        }
        for i in range(3)
    ]
    body = make_select_json(["db", "database", "xref"], rows)
    svc = _service(FakeSparqlClient([("rdfs:seeAlso", body)]))

    async def _exists(_accession: str) -> None:
        return None

    monkeypatch.setattr(svc, "require_entry", _exists)
    out = await svc.get_cross_references("P0DTD1", response_mode="standard")
    assert out["total"] == 3
    assert out["has_more"] is True


async def test_lowered_explicit_limit_is_reported_as_truncated() -> None:
    body = make_select_json(["s"], [{"s": str(i)} for i in range(5)])
    svc = _service(FakeSparqlClient([("SELECT", body)]), default_limit=5, max_limit=5)
    out = await svc.run_query("SELECT ?s WHERE { ?s ?p ?o } LIMIT 50")
    assert out["truncated"]["returned"] == 5
    assert out["_meta"]["pagination"]["has_more"] is True
    within = await svc.run_query("SELECT ?s WHERE { ?s ?p ?o } LIMIT 5")
    assert "truncated" not in within


@pytest.mark.parametrize("status", [403, 404, 408])
@respx.mock
async def test_endpoint_refusal_is_not_a_query_error(status: int) -> None:
    respx.post(ENDPOINT).mock(return_value=httpx.Response(status))
    async with SparqlClient(SparqlEndpointConfig(timeout=5, max_retries=0)) as client:
        with pytest.raises(ServiceUnavailableError):
            await client.execute("ASK { ?s ?p ?o }")


@respx.mock
async def test_unreadable_200_body_is_unavailable() -> None:
    respx.post(ENDPOINT).mock(return_value=httpx.Response(200, text='{"head": {"vars"'))
    async with SparqlClient(SparqlEndpointConfig(timeout=5, max_retries=0)) as client:
        with pytest.raises(ServiceUnavailableError):
            await client.execute("ASK { ?s ?p ?o }")


def test_cache_settings_reach_the_service(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_adapters, "_service", None)
    monkeypatch.setattr(service_adapters.settings, "cache", CacheConfigModel(size=7, ttl=11))
    svc = service_adapters.get_sparql_service()
    assert (svc._cache._maxsize, svc._cache._ttl) == (7, 11)
