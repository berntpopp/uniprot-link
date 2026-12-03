"""SPARQL power tool and curated example-catalog tools."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import Field

from uniprot_link.mcp.annotations import READ_ONLY_OPEN_WORLD
from uniprot_link.mcp.envelope import McpErrorContext, run_mcp_tool
from uniprot_link.mcp.next_commands import after_get_example, after_search_sparql, cmd
from uniprot_link.mcp.service_adapters import get_sparql_service

if TYPE_CHECKING:
    from fastmcp import FastMCP


def register_query_tools(mcp: FastMCP) -> None:
    """Register the raw-query and example-catalog tools."""

    @mcp.tool(
        name="search_sparql_query",
        output_schema=None,
        title="Search via SPARQL Query",
        annotations=READ_ONLY_OPEN_WORLD,
        tags={"sparql", "power"},
        description=(
            "Run a bounded SPARQL SELECT/ASK query against the UniProt endpoint; "
            "returns SELECT results as columns+rows JSON, ASK as a boolean. SERVICE "
            "federation and graph-returning CONSTRUCT/DESCRIBE forms are rejected. "
            "A LIMIT is auto-injected into unbounded SELECTs (see `_meta`/`truncated`). "
            "This is the escape hatch for anything the typed tools do not cover -- "
            "seed queries from search_example_queries. Use uniprot://prefixes for the "
            "standard PREFIX block. Broad, unanchored queries can take 10-60 s; "
            "bound lookups (anchored on an accession/gene/taxon) return in <2 s. "
            "Signature: search_sparql_query(query, result_format=, limit=, timeout_seconds=)."
        ),
    )
    async def search_sparql_query(
        query: Annotated[
            str,
            Field(
                description=(
                    "A complete SPARQL 1.1 query string. SELECT/ASK only; SERVICE "
                    "federation and CONSTRUCT/DESCRIBE are rejected. An unbounded "
                    "SELECT gets an auto-injected LIMIT."
                ),
                min_length=8,
                max_length=20000,
                examples=[
                    "PREFIX up: <http://purl.uniprot.org/core/>\n"
                    "SELECT ?protein WHERE { ?protein a up:Protein } LIMIT 1"
                ],
            ),
        ],
        result_format: Annotated[
            Literal["json", "xml", "csv", "tsv"],
            Field(description="Result serialisation. Use json for SELECT/ASK."),
        ] = "json",
        limit: Annotated[
            int | None,
            Field(description="LIMIT to inject when a SELECT lacks one (capped at 10000).", ge=1),
        ] = None,
        timeout_seconds: Annotated[
            int | None,
            Field(description="Per-call timeout override in seconds.", ge=1, le=120),
        ] = None,
    ) -> dict[str, Any]:
        async def call() -> dict[str, Any]:
            service = get_sparql_service()
            payload = await service.run_query(
                query,
                result_format=result_format,
                limit=limit,
                timeout=float(timeout_seconds) if timeout_seconds else None,
            )
            payload.setdefault("_meta", {})["next_commands"] = after_search_sparql(payload)
            return payload

        return await run_mcp_tool(
            "search_sparql_query",
            call,
            context=McpErrorContext("search_sparql_query", fallback=cmd("search_example_queries")),
        )

    @mcp.tool(
        name="search_example_queries",
        output_schema=None,
        title="Search Example Queries",
        annotations=READ_ONLY_OPEN_WORLD,
        tags={"sparql", "examples"},
        description=(
            "Search UniProt's 126 curated, executable SPARQL example queries by "
            "free text over their descriptions and keyword tags (e.g. 'disease', "
            "'3D structure', 'cross-reference', 'taxonomy'). Returns example ids, "
            "descriptions, tags, and query types. Fetch the full query text with "
            "get_example_query, then run it via search_sparql_query. The best way to "
            "learn how to query UniProt. "
            "Signature: search_example_queries(text=, limit=)."
        ),
    )
    async def search_example_queries(
        text: Annotated[
            str | None,
            Field(description="Free-text filter over descriptions and keywords.", max_length=200),
        ] = None,
        limit: Annotated[int, Field(description="Max examples to return.", ge=1, le=126)] = 25,
    ) -> dict[str, Any]:
        async def call() -> dict[str, Any]:
            service = get_sparql_service()
            payload = await service.search_examples(text, limit)
            ids = [e["example_id"] for e in payload["examples"][:3] if e.get("example_id")]
            if ids:
                payload.setdefault("_meta", {})["next_commands"] = [
                    cmd("get_example_query", example_id=ids[0])
                ]
            return payload

        return await run_mcp_tool(
            "search_example_queries", call, context=McpErrorContext("search_example_queries")
        )

    @mcp.tool(
        name="get_example_query",
        output_schema=None,
        title="Get Example Query",
        annotations=READ_ONLY_OPEN_WORLD,
        tags={"sparql", "examples"},
        description=(
            "Fetch one curated example's full SPARQL text, description, keyword tags, "
            "and any federated endpoints it joins. Pass an example_id (full IRI) from "
            "search_example_queries. `_meta.next_commands` offers to run it directly "
            "via search_sparql_query. "
            "Signature: get_example_query(example_id)."
        ),
    )
    async def get_example_query(
        example_id: Annotated[
            str,
            Field(
                description="Full example IRI from search_example_queries.",
                min_length=10,
                examples=[
                    "https://sparql.uniprot.org/.well-known/sparql-examples/"
                    "121_proteins_and_diseases_linked"
                ],
            ),
        ],
    ) -> dict[str, Any]:
        async def call() -> dict[str, Any]:
            service = get_sparql_service()
            payload = await service.get_example(example_id)
            payload["_meta"] = {"next_commands": after_get_example(payload.get("query"))}
            return payload

        return await run_mcp_tool(
            "get_example_query", call, context=McpErrorContext("get_example_query")
        )
