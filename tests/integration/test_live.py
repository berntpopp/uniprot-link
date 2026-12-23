"""Integration tests against the live UniProt SPARQL endpoint.

Run with: `make test-integration` (or `pytest -m integration`). Skipped by the
default unit-test path. These confirm the query builders still match the live
data model and stay within timeouts.
"""

from __future__ import annotations

import pytest

from uniprot_link.api.client import SparqlClient
from uniprot_link.config import SparqlEndpointConfig
from uniprot_link.services.sparql_service import SparqlService

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest.fixture
async def service():  # type: ignore[no-untyped-def]
    config = SparqlEndpointConfig(timeout=40)
    client = SparqlClient(config)
    svc = SparqlService(client, config)
    yield svc
    await client.aclose()


async def test_get_protein_app(service: SparqlService) -> None:
    out = await service.get_protein("P05067")
    assert out["mnemonic"] == "A4_HUMAN"
    assert out["genes"] == ["APP"]
    assert out["sequence_length"] == 770


async def test_get_protein_bogus_is_not_found_live(service: SparqlService) -> None:
    from uniprot_link.exceptions import NotFoundError

    with pytest.raises(NotFoundError):
        await service.get_protein("Q1ZZZ1")


async def test_features_bogus_is_not_found_live(service: SparqlService) -> None:
    from uniprot_link.exceptions import NotFoundError

    with pytest.raises(NotFoundError):
        await service.get_features("Q1ZZZ1")


async def test_find_proteins_brca1(service: SparqlService) -> None:
    out = await service.find_proteins(gene="BRCA1", organism_taxon=9606, reviewed=True, limit=5)
    assert out["count"] >= 1
    assert any(p["accession"] == "P38398" for p in out["proteins"])


async def test_sequence_canonical(service: SparqlService) -> None:
    out = await service.get_sequence("P05067")
    assert out["canonical"]["length"] == 770
    # compact (default) returns a preview; the full string is in standard/full.
    assert out["canonical"]["sequence_preview"].startswith("MLPGLALL")
    full = await service.get_sequence("P05067", response_mode="standard")
    assert full["canonical"]["sequence"].startswith("MLPGLALL")


async def test_diseases_brca1(service: SparqlService) -> None:
    out = await service.get_diseases("P38398")
    assert out["count"] >= 1
    assert any("cancer" in (d.get("disease") or "").lower() for d in out["diseases"])


async def test_disease_carries_mim(service: SparqlService) -> None:
    res = await service.get_diseases("P38398")
    assert any(d.get("mim") for d in res["diseases"])


async def test_multiword_example_search_returns_hits(service: SparqlService) -> None:
    res = await service.search_examples("protein domain architecture", 25)
    assert res["count"] > 0


async def test_example_search_text_filter_is_applied_live(service: SparqlService) -> None:
    """The text path must round-trip on QLever (no EXISTS HTTP 400) AND actually
    filter: a real token returns hits, a nonsense token returns none. A surviving
    FILTER EXISTS would raise here instead of returning a result set."""
    hits = await service.search_examples("disease", limit=25)
    assert hits["count"] > 0
    none = await service.search_examples("zzqqxxnotaword", limit=25)
    assert none["count"] == 0


async def test_obsolete_entry_is_flagged_live(service: SparqlService) -> None:
    """F-OBS: an obsolete accession is flagged, never presented as a live entry."""
    from uniprot_link.exceptions import ObsoleteEntryError

    # Z9Z9Z9: obsolete (redundant-proteome member), no replacement.
    out = await service.get_protein("Z9Z9Z9")
    assert out["obsolete"] is True
    assert out["obsolete_reason"] == "deleted"
    assert "sequence_length" not in out  # nothing fabricated
    with pytest.raises(ObsoleteEntryError):
        await service.get_sequence("Z9Z9Z9")


async def test_demerged_entry_reports_replacement_live(service: SparqlService) -> None:
    """F-OBS: a demerged accession reports its live replacement(s).

    Pinned to A0A075B5G1 -- the maintainers' canonical multi-replacement example
    (three ``up:replacedBy`` targets, C0HM11/12/13). The previous pin A0A009K1D9
    was reclassified upstream into a deleted redundant-proteome member with no
    replacement, so it no longer exercises the demerged path.
    """
    out = await service.get_protein("A0A075B5G1")
    assert out["obsolete"] is True
    assert out["obsolete_reason"] == "demerged"
    assert "C0HM11" in out["replaced_by"]


async def test_bogus_isoform_index_is_not_found_live(service: SparqlService) -> None:
    """F-ISO: a nonexistent isoform index is rejected, not collapsed to the parent."""
    from uniprot_link.exceptions import NotFoundError

    with pytest.raises(NotFoundError):
        await service.get_protein("P05067-99")
    real = await service.get_protein("P05067-2")
    assert real["accession"] == "P05067"
    assert real["requested_accession"] == "P05067-2"
    assert real["isoform"] == "P05067-2"


async def test_features_isoform_returns_base_features_live(service: SparqlService) -> None:
    """F1: an isoform accession returns the entry's features + an isoform note (never silent 0)."""
    iso = await service.get_features("P05067-2", ["domain", "region"])
    canonical = await service.get_features("P05067", ["domain", "region"])
    assert iso["count"] == canonical["count"]
    assert iso["count"] >= 1
    assert iso["accession"] == "P05067"
    assert iso["requested_accession"] == "P05067-2"
    assert "isoform_note" in iso


async def test_go_terms_isoform_returns_entry_terms_live(service: SparqlService) -> None:
    """F1-twin: GO terms for an isoform accession resolve to the entry's terms."""
    iso = await service.get_go_terms("P05067-2")
    assert iso["count"] >= 1
    assert iso["requested_accession"] == "P05067-2"


async def test_sequence_isoform_specific_live(service: SparqlService) -> None:
    """F2: an isoform accession returns THAT isoform's specific sequence, not not_found."""
    iso = await service.get_sequence("P05067-2", response_mode="standard")
    assert iso["accession"] == "P05067"
    assert iso["requested_isoform"] == "P05067-2"
    assert iso["canonical"]["isoform"] == "P05067-2"
    assert iso["isoforms"] == []
    # isoform-specific: its own sequence, and a (computed) mass since up:mass is
    # canonical-only.
    assert iso["canonical"]["sequence"]
    assert iso["canonical"]["length"] != 770  # differs from the canonical -1
    assert isinstance(iso["canonical"]["mass_da"], int)


async def test_sequence_canonical_only_live(service: SparqlService) -> None:
    """F7: canonical_only returns only the canonical isoform for a multi-isoform entry."""
    res = await service.get_sequence("P05067", canonical_only=True, response_mode="minimal")
    assert res["isoforms"] == []
    assert res["isoform_count"] >= 2  # APP has many isoforms; count stays truthful
    assert res["canonical"]["isoform"] == "P05067-1"


async def test_find_proteins_mnemonic_fast_path_live(service: SparqlService) -> None:
    """F3: an exact mnemonic anchor resolves correctly via the single-query fast path."""
    res = await service.find_proteins(mnemonic="NAA10_HUMAN")
    assert res["count"] == 1
    assert res["proteins"][0]["accession"] == "P41227"


async def test_find_proteins_gene_surfaces_reviewed_count_live(service: SparqlService) -> None:
    """F9: a bare gene anchor discloses reviewed_count (Swiss-Prot vs TrEMBL)."""
    res = await service.find_proteins(gene="BRCA1", organism_taxon=9606, limit=25)
    assert "reviewed_count" in res
    assert res["reviewed_count"] >= 1


async def test_get_protein_presence_flags_live(service: SparqlService) -> None:
    """Content-aware chaining: APP has variants, diseases, and PDB structures."""
    out = await service.get_protein("P05067")
    assert out["has_variants"] is True
    assert out["has_diseases"] is True
    assert out["has_structure"] is True


async def test_variants_brca1(service: SparqlService) -> None:
    out = await service.get_variants("P38398", limit=50)
    assert out["count"] >= 1
    assert all("begin" in v for v in out["variants"])


async def test_protein_variants_position_range(service: SparqlService) -> None:
    out = await service.get_variants("P38398", limit=2, position_start=100, position_end=200)
    assert out["variants"]
    assert out["count"] == 2
    assert out["truncated"]["returned"] == 2
    assert out["truncated"]["total"] > 2
    assert out["position_range"] == {
        "start": 100,
        "end": 200,
        "semantics": "inclusive_overlap",
    }
    assert all(v["end"] >= 100 and v["begin"] <= 200 for v in out["variants"])


async def test_variants_have_populated_diseases(service: SparqlService) -> None:
    res = await service.get_variants("P38398", 200)
    assert any(v.get("diseases") for v in res["variants"])


async def test_variants_disease_only(service: SparqlService) -> None:
    res = await service.get_variants("P38398", 200, disease_associated_only=True)
    assert res["variants"]
    assert all(v["diseases"] for v in res["variants"])


async def test_features_domain_filter_matches_extent(service: SparqlService) -> None:
    res = await service.get_features("P38398", ["domain"])
    assert res["count"] >= 2
    assert all(f["type"] == "domain" for f in res["features"])


async def test_run_query_limit_injection(service: SparqlService) -> None:
    out = await service.run_query(
        "PREFIX up: <http://purl.uniprot.org/core/> SELECT ?t WHERE { ?t a up:Taxon }",
        limit=3,
    )
    assert out["query_type"] == "SELECT"
    assert out["row_count"] <= 3
    assert out["limit_injected"] is True


async def test_taxon_resolution(service: SparqlService) -> None:
    out = await service.get_taxon("9606", include_lineage=False)
    assert out["scientific_name"] == "Homo sapiens"


async def test_taxon_human_direct_parent_is_homo(service: SparqlService) -> None:
    res = await service.get_taxon("9606", include_lineage=True)
    assert res["parent_taxon_id"] == "9605"
    assert res["parent_name"] == "Homo"
    assert res["lineage"][0]["scientific_name"] == "Homo"
    assert res["lineage"][-1]["scientific_name"] in {"Eukaryota", "cellular organisms"}


async def test_example_catalog(service: SparqlService) -> None:
    found = await service.search_examples("disease", limit=3)
    assert found["count"] >= 1
    example_id = found["examples"][0]["example_id"]
    detail = await service.get_example(example_id)
    assert detail["query"]
    assert "SELECT" in detail["query"].upper() or "ASK" in detail["query"].upper()


async def test_go_terms_real_aspects(service: SparqlService) -> None:
    res = await service.get_go_terms("P38398")
    assert {"biological_process", "molecular_function", "cellular_component"} <= set(
        res["by_aspect"]
    )
    assert "unknown" not in res["by_aspect"]


async def test_variants_wildtype_and_notation(service: SparqlService) -> None:
    res = await service.get_variants("Q96T60", 200)
    by_pos = {v["begin"]: v for v in res["variants"]}
    assert by_pos[176]["wild_type"] == "L"
    assert by_pos[176]["notation"] == "L176F"
    assert by_pos[408]["variant_type"] == "other"
    assert "notation" not in by_pos[408]


async def test_run_query_rejects_writes(service: SparqlService) -> None:
    from uniprot_link.exceptions import InvalidInputError

    with pytest.raises(InvalidInputError):
        await service.run_query("INSERT DATA { <a> <b> <c> }")


async def test_map_identifiers_is_focused(service: SparqlService) -> None:
    mapped = await service.map_identifiers("P38398")
    full = await service.get_cross_references("P38398")
    assert mapped["database_count"] <= full["database_count"]
    assert mapped["requested_databases"]


# --- v0.4.0 uplift live assertions -------------------------------------------


async def test_features_natural_variant_round_trips_live(service: SparqlService) -> None:
    # Bug 1: a type the dump emits must re-filter successfully.
    res = await service.get_features("Q96T60", ["natural_variant"])
    assert res["count"] >= 1
    assert all(f["type"] == "natural_variant" for f in res["features"])


async def test_features_unknown_type_returns_allowed_live(service: SparqlService) -> None:
    # Bug 2: the full vocabulary is in structured `allowed`, never truncated.
    from uniprot_link.exceptions import InvalidInputError

    with pytest.raises(InvalidInputError) as exc:
        await service.get_features("Q96T60", ["definitely_not_a_type"])
    assert exc.value.allowed and "domain" in exc.value.allowed


async def test_sequence_compact_is_windowed_live(service: SparqlService) -> None:
    # Bug 6: compact returns a preview, standard the full string.
    compact = await service.get_sequence("P05067", response_mode="compact")
    assert "sequence" not in compact["canonical"]
    assert compact["canonical"]["sequence_truncated"] is True
    standard = await service.get_sequence("P05067", response_mode="standard")
    assert len(standard["canonical"]["sequence"]) == standard["canonical"]["length"]


async def test_taxon_by_name_has_timing_and_rank_live(service: SparqlService) -> None:
    # Bug 5: by-name parity (timing + rank present).
    res = await service.get_taxon("Homo sapiens")
    assert "elapsed_ms" in res and "cached" in res
    top = next((m for m in res["matches"] if m["taxon_id"] == "9606"), None)
    assert top is not None and top.get("rank")


async def test_diseases_have_distinct_definitions_live(service: SparqlService) -> None:
    # Bug 9: definition is the clinical text, distinct per disease.
    res = await service.get_diseases("Q96T60")
    # definition is now a fenced untrusted_text object; compare on its .text.
    defs = {d["disease"]: (d.get("definition") or {}).get("text") for d in res["diseases"]}
    assert all(defs.values())  # every disease has a definition
    assert len(set(defs.values())) == len(defs)  # and they differ


async def test_go_terms_have_evidence_codes_live(service: SparqlService) -> None:
    # Bug 10: ECO/GO evidence present on at least one term.
    res = await service.get_go_terms("Q96T60")
    terms = [t for aspect in res["by_aspect"].values() for t in aspect]
    assert any(t.get("evidence_codes") for t in terms)


async def test_find_proteins_default_page_is_responsive_live(service: SparqlService) -> None:
    # Latency: the reviewed-first default page should stay well under the old
    # 6-9s hotspot. A single wall-clock sample against the shared public endpoint
    # is too noisy to gate on -- transient contention can spike one cold call past
    # 20s -- so we take the FASTEST of a few cold attempts. Distinct `limit` values
    # are distinct cache keys, so every attempt is a genuine cold measurement; the
    # minimum isolates the query's own cost from endpoint queueing, while a real
    # regression to the old hotspot would push even the best attempt over the bound.
    best = float("inf")
    for limit in (10, 11, 12):
        res = await service.find_proteins(keyword="KW-0007", limit=limit)
        assert res["count"] >= 1
        assert res["cached"] is False  # ensure a cold sample, not a warm-cache hit
        best = min(best, res["elapsed_ms"])
    assert best < 6000, f"fastest of 3 cold attempts was {best:.0f} ms"


async def test_find_proteins_reviewed_first_live(service: SparqlService) -> None:
    res = await service.find_proteins(gene="BRCA1", organism_taxon=9606, limit=5)
    assert any(p["accession"] == "P38398" for p in res["proteins"])
    assert res["proteins"][0]["reviewed"] is True


async def test_malformed_query_gives_actionable_error_live(service: SparqlService) -> None:
    # Bug 11: a malformed query yields query_syntax_error (detail or hint).
    from uniprot_link.exceptions import QuerySyntaxError

    with pytest.raises(QuerySyntaxError):
        await service.run_query("SELECT ?x WHERE { FILTER(")


async def test_example_search_has_no_duplicate_ids_live(service: SparqlService) -> None:
    # Bug 12: dedupe by example id.
    res = await service.search_examples("domain", limit=25)
    ids = [e["example_id"] for e in res["examples"]]
    assert len(ids) == len(set(ids))


async def test_common_taxa_ids_resolve_live(service: SparqlService) -> None:
    """v0.5.0 C3: every curated taxon id resolves; scientific name is consistent."""
    from uniprot_link.services.constants import _COMMON_TAXA_RECORDS

    for sci, _common, _rank, tid, _aliases in _COMMON_TAXA_RECORDS:
        out = await service.get_taxon(tid)
        got = out["scientific_name"].lower()
        # The curated name shares its leading binomial with the endpoint's.
        assert sci.lower().split(" (")[0][:12] in got, f"{tid}: {sci!r} vs {got!r}"


async def test_get_taxon_common_name_is_instant_live(service: SparqlService) -> None:
    """v0.5.0 C3: a common organism name resolves with no network round-trip."""
    out = await service.get_taxon("Homo sapiens")
    assert out["match_source"] == "curated_common_index"
    assert out["matches"][0]["taxon_id"] == "9606"
    assert out["elapsed_ms"] == 0.0


async def test_features_domain_region_hint_live(service: SparqlService) -> None:
    """v0.5.0 C4: ['domain'] on PNKP nudges toward region-typed architecture."""
    out = await service.get_features("Q96T60", ["domain"])
    hint = out["domain_region_hint"]
    assert hint["suggestion"]["arguments"]["feature_types"] == ["domain", "region"]
    # And the region-inclusive query surfaces the catalytic/kinase regions.
    both = await service.get_features("Q96T60", ["domain", "region"])
    assert both["count"] > out["count"]
    assert "domain_region_hint" not in both


async def test_isoform_mass_is_computed_live(service: SparqlService) -> None:
    """v0.5.0 C7: a non-canonical isoform gets a computed (non-null) mass."""
    out = await service.get_sequence("Q96T60", response_mode="standard")
    assert out["isoform_count"] >= 2
    iso2 = next(s for s in out["isoforms"] if s["isoform"] == "Q96T60-2")
    assert isinstance(iso2["mass_da"], int)
    assert iso2["mass_da"] > 0
    assert iso2["mass_computed"] is True


async def test_pnkp_resolves_in_one_call_with_taxon_alias() -> None:
    """The assessment's cold path: find PNKP via the `taxon` alias in ONE call."""
    import json

    from uniprot_link.mcp.facade import create_uniprot_mcp

    mcp = create_uniprot_mcp()
    result = await mcp.call_tool(
        "find_proteins", {"gene_symbol": "PNKP", "taxon": "9606", "reviewed": True}
    )
    sc = result.structured_content
    env = sc if isinstance(sc, dict) else json.loads(result.content[0].text)
    assert env["success"] is True
    assert env["_meta"]["argument_aliases_applied"] == [["taxon", "organism_taxon"]]
    accessions = [p["accession"] for p in env["result"]["proteins"]]
    assert "Q96T60" in accessions
