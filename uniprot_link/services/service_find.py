"""UniProtKB discovery (find_proteins) for the SPARQL service.

Split out of :mod:`sparql_service` for the 600-line cap. ``SparqlService`` mixes
this in, so ``find_proteins`` keeps using the shared ``ServiceBase`` primitives
(``self._select_timed`` / ``self._count``). Houses the reviewed-first pagination
and the F3 latency paths (mnemonic fast-path + concurrent reviewed-first legs).
"""

from __future__ import annotations

import asyncio
from typing import Any

from uniprot_link.exceptions import (
    InvalidInputError,
    QueryTimeoutError,
    RateLimitError,
    ServiceUnavailableError,
)
from uniprot_link.services import queries as Q
from uniprot_link.services import shaping as S
from uniprot_link.services.service_base import ServiceBase, _sort_by_mnemonic, with_pagination
from uniprot_link.services.taxon_resolution import TaxonResolutionMixin


class FindProteinsServiceMixin(TaxonResolutionMixin, ServiceBase):
    """find_proteins / find_proteins_batch and their reviewed-first pagination."""

    async def find_proteins(self, **kwargs: Any) -> dict[str, Any]:
        """Search UniProtKB by structured filters.

        Reviewed-first by default: when ``reviewed`` is unset, the Swiss-Prot
        segment is queried (and ranked) before TrEMBL. Each returned page is
        sorted by mnemonic in Python — the builder emits no SPARQL ORDER BY (a
        pre-LIMIT global sort was the latency hotspot).
        """
        limit = Q.clamp_limit(kwargs.pop("limit", 25), default=25, maximum=200)
        offset = max(0, int(kwargs.pop("offset", 0)))
        reviewed = kwargs.pop("reviewed", None)
        raw_organism_taxon = kwargs.pop("organism_taxon", None)
        organism_taxon = await self.resolve_organism_taxon(raw_organism_taxon)
        if organism_taxon is not None:
            kwargs["organism_taxon"] = organism_taxon
        reviewed_count: int | None = None
        if reviewed is not None:
            query = Q.find_proteins(limit=limit, offset=offset, reviewed=reviewed, **kwargs)
            result, qmeta = await self._select_timed(query)
            proteins = _sort_by_mnemonic(S.shape_find_proteins(result))
        elif kwargs.get("mnemonic"):
            # F3 fast-path: a mnemonic is unique -> one bound query, no reviewed-first
            # split and no redundant TrEMBL scan (~8s -> ~4.5s, live-verified).
            query = Q.find_proteins(limit=limit, offset=offset, **kwargs)
            result, qmeta = await self._select_timed(query)
            proteins = _sort_by_mnemonic(S.shape_find_proteins(result))
            reviewed_count = sum(1 for p in proteins if p.get("reviewed"))
        elif offset == 0:
            proteins, qmeta, reviewed_count = await self._find_reviewed_first_concurrent(
                kwargs, limit
            )
        else:
            proteins, qmeta, reviewed_count = await self._find_reviewed_first(kwargs, limit, offset)
        payload: dict[str, Any] = {"count": len(proteins), "proteins": proteins, **qmeta}
        gene = str(kwargs.get("gene") or "").strip()
        form = (Q.foreign_gene_form(gene) or ("symbol",))[0]
        ambiguous = form == "bare_number" or (form == "symbol" and Q.is_valid_accession(gene))
        if ambiguous and not proteins and offset == 0:
            # Searched as a gene name (phage genes are numbered; P2RY10 has the accession
            # shape) and matched nothing: most likely an id, so never a silent empty.
            raise Q.unsupported_gene_identifier(gene, "gene_symbol")
        if form == "bare_number":
            payload["hint"] = (
                "The number was read as a gene name; for an NCBI Gene id pass NCBIGene:<n>."
            )
        elif form != "symbol":
            payload["resolved_from"] = {"input": gene, "form": form}
            revs = [p["accession"] for p in proteins if p.get("reviewed")]
            complete = reviewed_count is not None or len(proteins) < limit
            if len(revs) == 1 and complete and reviewed_count in (None, 1):
                # Only an id naming exactly one reviewed entry resolves to an accession.
                payload["resolved_from"]["resolved_to"] = revs[0]
        if isinstance(raw_organism_taxon, str):
            payload["_meta"] = {"resolved_organism_taxon": organism_taxon}
        if reviewed is None and reviewed_count is not None:
            # F9: disclose how many of the (reviewed-first) results are Swiss-Prot,
            # so a gene page dominated by TrEMBL is never mistaken for "all there is".
            payload["reviewed_count"] = reviewed_count
            # The hint is about THIS page: past offset 0 the segment total differs.
            on_page = sum(1 for p in proteins if p.get("reviewed"))
            if len(proteins) > on_page:
                payload["reviewed_hint"] = (
                    f"{on_page} of the returned entries are reviewed (Swiss-Prot); "
                    "pass reviewed=true to exclude unreviewed TrEMBL entries."
                )
        if len(proteins) >= limit:
            # A grand COUNT (anchors only; reviewed honored) gives the true total --
            # run only on a full page, so the common single-page call pays nothing.
            # The page is already complete, so a failed COUNT costs the total, not the page.
            try:
                total = await self._count(Q.find_proteins(reviewed=reviewed, count=True, **kwargs))
            except QueryTimeoutError, RateLimitError, ServiceUnavailableError:
                total = None
            payload["truncated"] = {
                "returned": len(proteins),
                **({"total": total} if total is not None else {}),
                "reason": f"page limit {limit} reached",
                "recovery": f"call again with offset={offset + limit}.",
            }
            has_more = total > offset + len(proteins) if total is not None else True
            return with_pagination(payload, total, has_more)
        return with_pagination(payload, offset + len(proteins), False)

    async def find_proteins_batch(
        self,
        genes: list[str],
        organism_taxon: int | str | None = None,
        reviewed: bool | None = None,
        limit_per_gene: int = 5,
    ) -> dict[str, Any]:
        """Resolve several gene symbols to entries CONCURRENTLY (Part 1 latency).

        N genes cost ~one cold round-trip instead of N sequential ones (the felt
        cost of a multi-gene task). Returns a gene->accessions map, a flat
        gene-tagged protein list, and the genes that resolved to nothing (so an
        unresolved symbol is never a silent empty).
        """
        unique: list[str] = []
        seen: set[str] = set()
        for raw in genes:
            g = (raw or "").strip()
            if g and g.lower() not in seen:
                seen.add(g.lower())
                unique.append(g)
        if not unique:
            raise InvalidInputError(
                "find_proteins_batch needs at least one gene symbol.", field="genes"
            )
        per_gene = Q.clamp_limit(limit_per_gene, default=5, maximum=25)
        raw_organism_taxon = organism_taxon
        organism_taxon = await self.resolve_organism_taxon(raw_organism_taxon)

        async def one(g: str) -> dict[str, Any]:
            try:
                return await self.find_proteins(
                    gene=g, organism_taxon=organism_taxon, reviewed=reviewed, limit=per_gene
                )
            except InvalidInputError as exc:
                if exc.converters is None:
                    raise
                # Per-item outcome: an id form this tool cannot take never fails the batch.
                return {"cached": True, "converter": next(iter(exc.converters), None)}

        results = await asyncio.gather(*(one(g) for g in unique))
        if all("converter" in result for result in results):
            # No item was looked up, so an empty success would read as "no such proteins":
            # answer as the single-gene tool does (Response-Envelope v1 section 2b).
            error = Q.unsupported_gene_identifier(unique[0], "gene_symbols")
            error.converters = [r["converter"] for r in results if r["converter"]]
            raise error
        by_gene: dict[str, list[str]] = {}
        proteins: list[dict[str, Any]] = []
        resolved: list[str] = []
        unresolved: list[str] = []
        reasons: dict[str, str] = {}
        converters: list[dict[str, Any]] = []
        resolved_from: list[dict[str, Any]] = []
        elapsed = 0.0
        cached = True
        for gene, result in zip(unique, results, strict=True):
            hits = result.get("proteins", [])
            accessions = [p["accession"] for p in hits if p.get("accession")]
            by_gene[gene] = accessions
            (resolved if accessions else unresolved).append(gene)
            if "converter" in result:
                reasons[gene] = "unsupported_identifier"
                if result["converter"]:
                    converters.append(result["converter"])
            elif not accessions:
                reasons[gene] = "not_found"
            if accessions and "resolved_from" in result:
                resolved_from.append(result["resolved_from"])
            proteins.extend({**p, "matched_gene": gene} for p in hits)
            # Legs run concurrently: wall-clock is the slowest leg; the batch is
            # only fully cached when every leg hit the cache.
            elapsed = max(elapsed, float(result.get("elapsed_ms", 0.0)))
            cached = cached and bool(result.get("cached", False))
        payload: dict[str, Any] = {
            "gene_count": len(unique),
            "count": len(proteins),
            "by_gene": by_gene,
            "proteins": proteins,
            "resolved_genes": resolved,
            "unresolved_genes": unresolved,
            "unresolved_reasons": reasons,
            "elapsed_ms": round(elapsed, 1),
            "cached": cached,
        }
        if resolved_from:
            payload["resolved_from"] = resolved_from
        if converters:
            payload["converters"] = converters
        if isinstance(raw_organism_taxon, str):
            payload["_meta"] = {"resolved_organism_taxon": organism_taxon}
        return payload

    async def _find_reviewed_first_concurrent(
        self, anchors: dict[str, Any], limit: int
    ) -> tuple[list[dict[str, Any]], dict[str, Any], int]:
        """offset==0 reviewed-first with the three legs run CONCURRENTLY (F3).

        The reviewed COUNT, the reviewed fill, and a speculative unreviewed fill are
        issued together, so wall-clock is the slowest single leg rather than their
        sum (the gene "no reviewed" worst case ~10s -> ~slowest-leg, live-verified).
        The unreviewed leg is speculative: it is awaited only when the reviewed
        segment does not fill the page, so a slow or failing TrEMBL scan can neither
        delay nor fail a page that never needed it.
        """
        primary = asyncio.gather(
            self._select_timed(Q.find_proteins(reviewed=True, count=True, **anchors)),
            self._select_timed(Q.find_proteins(reviewed=True, limit=limit, offset=0, **anchors)),
        )
        speculative = asyncio.create_task(
            self._select_timed(Q.find_proteins(reviewed=False, limit=limit, offset=0, **anchors))
        )
        try:
            (count_json, m_c), (rev_json, m_r) = await primary
            cr_rows = S.rows(count_json)
            cr = int(cr_rows[0]["n"]) if cr_rows and "n" in cr_rows[0] else 0
            collected = _sort_by_mnemonic(S.shape_find_proteins(rev_json))
            cached = m_c["cached"] and m_r["cached"]
            elapsed = max(m_c["elapsed_ms"], m_r["elapsed_ms"])
            remaining = limit - len(collected)
            if remaining > 0:
                unrev_json, m_u = await speculative
                collected.extend(_sort_by_mnemonic(S.shape_find_proteins(unrev_json))[:remaining])
                cached = cached and m_u["cached"]
                elapsed = max(elapsed, m_u["elapsed_ms"])
        finally:
            if not speculative.done():
                speculative.cancel()
            elif not speculative.cancelled():
                speculative.exception()  # mark an unused leg's failure as retrieved
        return collected, {"elapsed_ms": round(elapsed, 1), "cached": cached}, cr

    async def _find_reviewed_first(
        self, anchors: dict[str, Any], limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], dict[str, Any], int]:
        """Two-phase paginate (offset>0): Swiss-Prot (reviewed) segment, then TrEMBL fill.

        A cheap bound COUNT of the reviewed segment locates the boundary so the
        offset maps across the two segments. Most selective anchors are fully
        served by the reviewed segment in a single fill query. Returns the reviewed
        segment size ``cr`` for the F9 reviewed_count disclosure.
        """
        cr_json, m_count = await self._select_timed(
            Q.find_proteins(reviewed=True, count=True, **anchors)
        )
        cr_rows = S.rows(cr_json)
        cr = int(cr_rows[0]["n"]) if cr_rows and "n" in cr_rows[0] else 0
        elapsed = m_count["elapsed_ms"]
        cached = m_count["cached"]
        collected: list[dict[str, Any]] = []
        if offset < cr:
            r_limit = min(limit, cr - offset)
            rj, m_r = await self._select_timed(
                Q.find_proteins(reviewed=True, limit=r_limit, offset=offset, **anchors)
            )
            collected.extend(_sort_by_mnemonic(S.shape_find_proteins(rj)))
            elapsed += m_r["elapsed_ms"]
            cached = cached and m_r["cached"]
        remaining = limit - len(collected)
        if remaining > 0:
            u_offset = max(0, offset - cr)
            uj, m_u = await self._select_timed(
                Q.find_proteins(reviewed=False, limit=remaining, offset=u_offset, **anchors)
            )
            collected.extend(_sort_by_mnemonic(S.shape_find_proteins(uj)))
            elapsed += m_u["elapsed_ms"]
            cached = cached and m_u["cached"]
        return collected, {"elapsed_ms": round(elapsed, 1), "cached": cached}, cr
