"""SPARQL builders for UniProtKB protein lookups and searches.

Every builder returns a complete query string (prefix block + body). See
``validation`` for accession/taxon checks and escaping.
"""

from __future__ import annotations

import re

from uniprot_link.exceptions import InvalidInputError
from uniprot_link.services.constants import FEATURE_TYPES, prefix_block
from uniprot_link.services.queries.validation import (
    GENE_XREF_DATABASES,
    escape_literal,
    foreign_gene_form,
    unsupported_gene_identifier,
    validate_accession,
    validate_database_name,
    validate_taxon,
)

_UNAVAILABLE_FEATURE_TYPE_HINTS = {
    "dna_binding": (
        "'dna_binding' is not available from UniProt RDF: the source does not publish "
        "DNA_Binding_Annotation records, so this filter cannot truthfully answer a zero-match."
    )
}


def _variant_position_filter(
    *, position_start: int | None = None, position_end: int | None = None
) -> str:
    """Validate optional residue bounds and return an inclusive-overlap filter."""
    if position_start is not None and position_start < 1:
        raise InvalidInputError(
            "position_start must be a positive residue position.", field="position_start"
        )
    if position_end is not None and position_end < 1:
        raise InvalidInputError(
            "position_end must be a positive residue position.", field="position_end"
        )
    if position_start is not None and position_end is not None and position_start > position_end:
        raise InvalidInputError(
            "position_start must be less than or equal to position_end.",
            field="position_range",
        )
    conditions: list[str] = []
    if position_start is not None:
        conditions.append(f"?end >= {position_start}")
    if position_end is not None:
        conditions.append(f"?begin <= {position_end}")
    return f"\n  FILTER({' && '.join(conditions)})" if conditions else ""


def find_proteins(
    *,
    gene: str | None = None,
    mnemonic: str | None = None,
    ec_number: str | None = None,
    keyword: str | None = None,
    organism_taxon: str | int | None = None,
    organism_name: str | None = None,
    reviewed: bool | None = None,
    name_contains: str | None = None,
    limit: int = 25,
    offset: int = 0,
    count: bool = False,
) -> str:
    """Build a SELECT for proteins matching structured filters.

    At least one strong anchor (gene, mnemonic, ec_number, keyword) — or the
    pair (organism_taxon + name_contains) — is required to avoid scanning the
    48-billion-triple UniProtKB graph.

    ``count=True`` returns ``SELECT (COUNT(DISTINCT ?protein) AS ?n)`` with no
    ORDER BY/LIMIT — the cheap reviewed-segment size probe for the service's
    two-phase pagination.

    There is **no SPARQL ORDER BY**: a pre-LIMIT ``ORDER BY DESC(?reviewed)
    ?mnemonic`` sorted the full match set and was the find_proteins latency
    hotspot (8.7s -> ~3s on broad keywords, verified live). The service applies
    reviewed-first ranking via two bound segment queries and sorts each returned
    page by mnemonic in Python (``shaping``), per the AGENTS.md QLever discipline.
    """
    filters: list[str] = []
    strong = False

    if gene is not None:
        # gene_symbol is REQUIRED at the tool layer, but pydantic admits a blank /
        # whitespace-only string. Reject it here (named field) rather than splicing
        # an empty prefLabel that matches nothing with success:true (#30 review).
        gene_stripped = gene.strip()
        if not gene_stripped:
            raise InvalidInputError(
                "gene_symbol must not be blank (e.g. BRCA1).", field="gene_symbol"
            )
        form, ident = foreign_gene_form(gene_stripped) or ("symbol", "")
        if form in GENE_XREF_DATABASES:
            # HGNC / NCBI Gene id: UniProt's own cross-reference, one bound join.
            filters.append(
                "  ?protein rdfs:seeAlso "
                f"<http://purl.uniprot.org/{GENE_XREF_DATABASES[form]}/{ident}> ."
            )
        elif form not in ("symbol", "bare_number"):
            raise unsupported_gene_identifier(gene_stripped, "gene_symbol")
        else:
            g = escape_literal(gene_stripped)
            filters.append(
                f"  ?protein up:encodedBy ?_gene .\n"
                f'  {{ ?_gene skos:prefLabel "{g}" }} UNION {{ ?_gene skos:altLabel "{g}" }}'
            )
        strong = True
    if mnemonic:
        # A UniProtKB entry name is ``NAME_SPECIES`` (e.g. BRCA1_HUMAN). Reject a
        # malformed value with a named invalid_input rather than splicing it in to
        # silently match nothing (the silently-empty filter defect).
        raw_mnemonic = mnemonic.strip().upper()
        if not re.match(r"^[0-9A-Z]+_[0-9A-Z]+$", raw_mnemonic):
            raise InvalidInputError(
                "mnemonic: not a valid UniProtKB entry mnemonic (NAME_SPECIES, e.g. BRCA1_HUMAN).",
                field="mnemonic",
            )
        filters.append(f'  ?protein up:mnemonic "{escape_literal(raw_mnemonic)}" .')
        strong = True
    if ec_number:
        ec = ec_number.strip()
        if not re.match(r"^\d+(\.\d+){0,3}(\.-)*$", ec):
            raise InvalidInputError(
                "ec_number: not a valid EC number (e.g. 3.4.21.4).", field="ec_number"
            )
        filters.append(f"  ?protein up:enzyme <http://purl.uniprot.org/enzyme/{ec}> .")
        strong = True
    if keyword:
        kw_raw = keyword.strip()
        kw_match = re.match(r"^KW-?(\d+)$", kw_raw, re.IGNORECASE)
        if kw_match:
            # Keyword IRIs use the integer id with leading zeros stripped:
            # KW-0007 (Acetylation) -> .../keywords/7.
            kw_id = int(kw_match.group(1))
            filters.append(
                f"  ?protein up:classifiedWith <http://purl.uniprot.org/keywords/{kw_id}> ."
            )
        elif re.match(r"^[0-9A-Za-z][0-9A-Za-z '(),./+-]*$", kw_raw):
            # A keyword label (e.g. "3D-structure", "Zinc-finger"). A value that is
            # neither a KW-id nor a well-formed label (leading punctuation / control
            # chars) is rejected, not spliced in to silently match nothing.
            filters.append(
                f'  ?protein up:classifiedWith ?_kw . ?_kw skos:prefLabel "{escape_literal(kw_raw)}" .'
            )
        else:
            raise InvalidInputError(
                "keyword: not a valid UniProt keyword "
                "(a KW-id like KW-0007, or a keyword label like 'Acetylation').",
                field="keyword",
            )
        strong = True
    if organism_taxon is not None:
        tid = validate_taxon(organism_taxon)
        filters.append(f"  ?protein up:organism taxon:{tid} .")
    if organism_name:
        on = escape_literal(organism_name.strip())
        filters.append(
            f"  ?protein up:organism ?_org . ?_org up:scientificName ?_osn ."
            f' FILTER(CONTAINS(LCASE(?_osn), LCASE("{on}")))'
        )
    if reviewed is not None:
        filters.append(f"  ?protein up:reviewed {str(reviewed).lower()} .")

    has_pair_anchor = organism_taxon is not None and bool(name_contains)
    if not strong and not has_pair_anchor:
        raise InvalidInputError(
            "find_proteins needs at least one of: gene_symbol, mnemonic, ec_number, "
            "keyword (or organism_taxon together with name_contains). For broad text "
            "search use search_sparql_query or search_example_queries.",
            field="filters",
        )

    # `name` is OPTIONAL unless name_contains requires filtering on it. Keeping
    # universally-present fields (mnemonic/reviewed/organism) as REQUIRED joins
    # lets QLever do bound joins instead of materialising large OPTIONAL
    # relations, which is the difference between ~5s and a 45s timeout.
    #
    # F6: multi-word name_contains is matched per-WORD (each token must appear
    # somewhere in the name), not as one literal substring. "polynucleotide
    # kinase" therefore matches "Bifunctional polynucleotide phosphatase/kinase".
    # Single-word input is unchanged. Capped at 6 tokens to bound the query.
    name_tokens = [escape_literal(t) for t in name_contains.split()][:6] if name_contains else []
    if name_tokens:
        conditions = " && ".join(f'CONTAINS(LCASE(?name), LCASE("{t}"))' for t in name_tokens)
        name_pattern = f"  ?protein up:recommendedName/up:fullName ?name .\n  FILTER({conditions})"
    else:
        name_pattern = "  OPTIONAL { ?protein up:recommendedName/up:fullName ?name }"

    # No leading `?protein a up:Protein` anchor: it is a 48-billion-triple scan
    # that QLever must plan around, and it is redundant — the required
    # mnemonic/reviewed/organism (and any encodedBy) joins already imply
    # protein-hood. Leading with the selective filter keeps the join bound.
    body = "\n".join(filters)
    if count:
        # Include the name-filter join only when name_contains is the anchor
        # (the OPTIONAL name otherwise does not affect the count).
        name_join = name_pattern if name_contains else ""
        return f"""{prefix_block()}
SELECT (COUNT(DISTINCT ?protein) AS ?n)
WHERE {{
{body}
  ?protein up:mnemonic ?mnemonic ;
           up:reviewed ?reviewed ;
           up:organism ?taxid .
{name_join}
}}"""
    # No ORDER BY: the page is bound + LIMITed cheaply, then sorted in Python.
    return f"""{prefix_block()}
SELECT ?protein ?mnemonic ?reviewed ?name ?taxid ?organism
WHERE {{
{body}
  ?protein up:mnemonic ?mnemonic ;
           up:reviewed ?reviewed ;
           up:organism ?taxid .
  ?taxid up:scientificName ?organism .
{name_pattern}
}}
LIMIT {limit} OFFSET {offset}"""


def entry_status(accession: str) -> str:
    """Build a SELECT classifying an entry as active / obsolete / absent.

    0 rows -> absent. A row with ``up:obsolete true`` -> obsolete (with any
    ``up:replacedBy`` accessions). Otherwise active. When the accession carries a
    ``-N`` isoform suffix, a BOUND-over-OPTIONAL probe reports whether that isoform
    is real (so get_protein can reject a typo'd index, F-ISO). Obsolete entries keep
    ``a up:Protein`` (verified live on Z9Z9Z9 / A0A009K1D9), so the bare existence
    ASK could not distinguish them -- this query can.
    """
    acc = validate_accession(accession)
    base = acc.split("-")[0]
    iso_select = ""
    iso_bind = ""
    if "-" in acc:
        iso_select = " ?isoform_exists"
        # BOUND-over-OPTIONAL sub-SELECT (not EXISTS): the endpoint rejects EXISTS
        # in expression position with HTTP 400. Projects an xsd:boolean true/false.
        iso_bind = (
            f"\n  {{ SELECT (BOUND(?_iso) AS ?isoform_exists) WHERE {{"
            f" OPTIONAL {{ uniprotkb:{base} up:sequence isoform:{acc} . BIND(1 AS ?_iso) }}"
            f" }} LIMIT 1 }}"
        )
    return f"""{prefix_block()}
SELECT ?obsolete ?replacedBy{iso_select} WHERE {{
  uniprotkb:{base} a up:Protein .
  OPTIONAL {{ uniprotkb:{base} up:obsolete ?obsolete }}
  OPTIONAL {{ uniprotkb:{base} up:replacedBy ?replacedBy }}{iso_bind}
}}"""


def protein_summary(accession: str) -> str:
    """Build a SELECT for a single entry's core summary.

    Anchors directly on the entry IRI and isolates gene aggregation in a
    sub-SELECT so the outer query needs no GROUP BY over large literals (which
    otherwise times out on QLever).
    """
    acc = validate_accession(accession)
    base = acc.split("-")[0]
    return f"""{prefix_block()}
SELECT ?mnemonic ?reviewed ?fullName ?shortName ?existence ?genes
       ?organism ?commonName ?taxid ?mass ?length ?function ?created ?modified
       ?has_variants ?has_diseases ?has_structure
WHERE {{
  uniprotkb:{base} a up:Protein .
  # Presence flags via BOUND-over-OPTIONAL scalar sub-SELECTs (verified ~190 ms
  # live). The endpoint rejects EXISTS in expression position (BIND/FILTER) with
  # HTTP 400, so each flag is a single-row sub-SELECT projecting an xsd:boolean.
  {{ SELECT (BOUND(?_v) AS ?has_variants) WHERE {{
       OPTIONAL {{ uniprotkb:{base} up:annotation ?_v . ?_v a up:Natural_Variant_Annotation }} }} LIMIT 1 }}
  {{ SELECT (BOUND(?_d) AS ?has_diseases) WHERE {{
       OPTIONAL {{ uniprotkb:{base} up:annotation ?_d . ?_d a up:Disease_Annotation }} }} LIMIT 1 }}
  {{ SELECT (BOUND(?_x) AS ?has_structure) WHERE {{
       OPTIONAL {{ uniprotkb:{base} rdfs:seeAlso ?_x . ?_x up:database database:PDB }} }} LIMIT 1 }}
  OPTIONAL {{ uniprotkb:{base} up:mnemonic ?mnemonic }}
  OPTIONAL {{ uniprotkb:{base} up:reviewed ?reviewed }}
  OPTIONAL {{ uniprotkb:{base} up:recommendedName ?rn .
             OPTIONAL {{ ?rn up:fullName ?fullName }}
             OPTIONAL {{ ?rn up:shortName ?shortName }} }}
  OPTIONAL {{ uniprotkb:{base} up:existence ?existence }}
  OPTIONAL {{ uniprotkb:{base} up:organism ?taxid .
             OPTIONAL {{ ?taxid up:scientificName ?organism }}
             OPTIONAL {{ ?taxid up:commonName ?commonName }} }}
  OPTIONAL {{ uniprotkb:{base} up:created ?created }}
  OPTIONAL {{ uniprotkb:{base} up:modified ?modified }}
  OPTIONAL {{ isoform:{base}-1 up:mass ?mass ; rdf:value ?seqval .
             BIND(STRLEN(?seqval) AS ?length) }}
  OPTIONAL {{ uniprotkb:{base} up:annotation ?fa .
             ?fa a up:Function_Annotation ; rdfs:comment ?function }}
  OPTIONAL {{ SELECT (GROUP_CONCAT(DISTINCT ?g; separator=", ") AS ?genes)
             WHERE {{ uniprotkb:{base} up:encodedBy/skos:prefLabel ?g }} }}
}}
LIMIT 1"""


def protein_sequence(accession: str) -> str:
    """Build a SELECT for an entry's sequence(s) (canonical + isoforms).

    Anchors on the base entry so an isoform accession (``P05067-2``) still returns
    the full isoform set; the service then selects the requested isoform's specific
    sequence (F2 — anchoring on the isoform IRI returned no rows -> not_found).
    """
    acc = validate_accession(accession).split("-")[0]
    return f"""{prefix_block()}
SELECT ?isoform (STRLEN(?value) AS ?length) ?mass ?value
WHERE {{
  uniprotkb:{acc} up:sequence ?isoform .
  ?isoform rdf:value ?value .
  OPTIONAL {{ ?isoform up:mass ?mass }}
}}
ORDER BY ?isoform"""


def protein_features(
    accession: str, feature_types: list[str] | None = None, limit: int = 1000
) -> str:
    """Build a SELECT for sequence features with FALDO coordinates.

    A ``feature_types`` filter binds ``?type`` via ``VALUES`` *before* matching
    ``?a a ?type`` — a bound join. The earlier ``?a a ?type . FILTER(?type IN …)``
    form materialised every annotation's rdf:type (including superclasses) and
    was ~5x slower on QLever (e.g. 11s vs 2s for a single domain filter).

    ``limit`` only changes the trailing LIMIT integer (not the join shape), so it
    does not alter QLever's plan; the service passes its fetch cap and slices in Python.

    Features are entry-level: an isoform accession (``P05067-2``) is normalised to
    the base entry so the anchor is real (F1 — anchoring on the isoform IRI matched
    no annotations and silently returned 0 features).
    """
    acc = validate_accession(accession).split("-")[0]
    if feature_types:
        classes: list[str] = []
        for ft in feature_types:
            normalized = ft.strip().lower()
            cls = FEATURE_TYPES.get(normalized)
            if cls is None:
                hint = _UNAVAILABLE_FEATURE_TYPE_HINTS.get(normalized)
                # The full allowed list goes in the structured `allowed` field,
                # never the (length-capped) message — so it can never truncate.
                raise InvalidInputError(
                    (
                        f"Feature type '{normalized}' is unavailable from this source."
                        if hint
                        else "feature_types: unknown feature type. See allowed_values "
                        "or call get_server_capabilities (feature_types)."
                    ),
                    field="feature_types",
                    allowed=sorted(FEATURE_TYPES),
                    hint=hint or "feature_types keys are listed in get_server_capabilities.",
                )
            classes.append(f"up:{cls}")
        type_block = f"  VALUES ?type {{ {' '.join(classes)} }}\n  ?a a ?type .\n"
        type_guard = ""
    else:
        type_block = "  ?a a ?type .\n"
        type_guard = '\n  FILTER(STRSTARTS(STR(?type), "http://purl.uniprot.org/core/"))'
    return f"""{prefix_block()}
SELECT ?type ?begin ?end ?comment
WHERE {{
  uniprotkb:{acc} up:annotation ?a .
{type_block}  ?a up:range ?r .
  ?r faldo:begin/faldo:position ?begin .
  ?r faldo:end/faldo:position ?end .
  OPTIONAL {{ ?a rdfs:comment ?comment }}{type_guard}
}}
ORDER BY ?begin
LIMIT {limit}"""


def protein_variants(
    accession: str,
    limit: int = 200,
    disease_associated_only: bool = False,
    *,
    position_start: int | None = None,
    position_end: int | None = None,
) -> str:
    """Build a SELECT for natural-variant annotations.

    The FALDO range is a REQUIRED join with explicit hops (not a property path
    inside OPTIONAL) and there is no ORDER BY — both avoid QLever timeouts on
    heavily-variant entries. Rows are sorted disease-associated-first, then by
    position, during shaping.

    When ``disease_associated_only`` is True the ``skos:related`` disease join is
    REQUIRED rather than OPTIONAL, returning only disease-linked variants (a small
    set that fits any limit). ``disease_block`` is interpolated once, so it must
    already carry literal single braces, not the doubled f-string form.

    Optional residue bounds use inclusive interval overlap: an annotation is kept
    when its end is at or after ``position_start`` and its begin is at or before
    ``position_end``.
    """
    acc = validate_accession(accession).split("-")[0]
    position_filter = _variant_position_filter(
        position_start=position_start, position_end=position_end
    )
    if disease_associated_only:
        disease_block = "  ?a skos:related ?d . ?d skos:prefLabel ?disease ."
    else:
        disease_block = "  OPTIONAL { ?a skos:related ?d . ?d skos:prefLabel ?disease }"
    return f"""{prefix_block()}
SELECT ?begin ?end ?substitution ?wildType ?comment ?disease ?dbsnp
WHERE {{
  uniprotkb:{acc} up:annotation ?a .
  ?a a up:Natural_Variant_Annotation ; up:range ?r .
  ?r faldo:begin ?b . ?b faldo:position ?begin .
  ?r faldo:end ?e . ?e faldo:position ?end .{position_filter}
  OPTIONAL {{ ?a up:substitution ?substitution }}
  OPTIONAL {{ ?a rdfs:comment ?comment }}
{disease_block}
  OPTIONAL {{ ?a rdfs:seeAlso ?dbsnp . ?dbsnp up:database database:dbSNP }}
  OPTIONAL {{ isoform:{acc}-1 rdf:value ?seq }}
  BIND(SUBSTR(?seq, ?begin, 1 + ?end - ?begin) AS ?wildType)
}}
LIMIT {limit}"""


def protein_variants_count(
    accession: str,
    disease_associated_only: bool = False,
    *,
    position_start: int | None = None,
    position_end: int | None = None,
) -> str:
    """Build a cheap ``COUNT(DISTINCT ?a)`` of an entry's natural variants.

    Without residue bounds, counts typed annotations directly with no FALDO range
    join. Filtered counts add the same explicit FALDO joins and inclusive-overlap
    predicate as the data query, keeping the standardized truncation total truthful.
    Runs only when the variants page is truncated.
    """
    acc = validate_accession(accession).split("-")[0]
    position_filter = _variant_position_filter(
        position_start=position_start, position_end=position_end
    )
    range_block = ""
    if position_filter:
        range_block = (
            "  ?a up:range ?r .\n"
            "  ?r faldo:begin ?b . ?b faldo:position ?begin .\n"
            "  ?r faldo:end ?e . ?e faldo:position ?end .\n"
            f"{position_filter.lstrip()}\n"
        )
    disease = "  ?a skos:related ?d .\n" if disease_associated_only else ""
    return f"""{prefix_block()}
SELECT (COUNT(DISTINCT ?a) AS ?n)
WHERE {{
  uniprotkb:{acc} up:annotation ?a .
  ?a a up:Natural_Variant_Annotation .
{range_block}{disease}}}"""


def protein_diseases(accession: str) -> str:
    """Build a SELECT for disease annotations linked to an entry.

    Two distinct comments are returned: the *annotation* ``rdfs:comment``
    (involvement — "the disease is caused by variants affecting this entry") and
    the linked *disease vocabulary* entry's ``rdfs:comment`` (the clinical
    definition). The disease vocabulary has no ``skos:definition``; the
    definition lives on ``rdfs:comment`` of the ``up:Disease`` resource (verified
    live). Also surfaces the disease ``up:mnemonic`` (e.g. AOA4).
    """
    acc = validate_accession(accession).split("-")[0]
    return f"""{prefix_block()}
SELECT ?disease ?diseaseLabel ?comment ?definition ?mnemonic ?mim
WHERE {{
  uniprotkb:{acc} up:annotation ?a .
  ?a a up:Disease_Annotation .
  OPTIONAL {{ ?a rdfs:comment ?comment }}
  OPTIONAL {{
    ?a up:disease ?disease .
    ?disease skos:prefLabel ?diseaseLabel .
    OPTIONAL {{ ?disease rdfs:comment ?definition }}
    OPTIONAL {{ ?disease up:mnemonic ?mnemonic }}
    OPTIONAL {{ ?disease rdfs:seeAlso ?mim . ?mim up:database database:MIM }}
  }}
}}
ORDER BY ?diseaseLabel"""


# The largest entries carry several thousand xref rows (P0DTD1: 3974); the service
# reports a result that reaches this cap as incomplete.
XREF_ROW_CAP = 20_000


def protein_cross_references(accession: str, databases: list[str] | None = None) -> str:
    """Build a SELECT for cross-references grouped by database.

    Cross-references are entry-level: an isoform accession is normalised to the
    base entry (F1-twin — the isoform IRI carries no ``rdfs:seeAlso`` xrefs).
    """
    acc = validate_accession(accession).split("-")[0]
    db_filter = ""
    if databases:
        values = " ".join(
            f"<http://purl.uniprot.org/database/{validate_database_name(d)}>" for d in databases
        )
        db_filter = f"  VALUES ?db {{ {values} }}\n"
    # Family/domain signature xrefs carry their entry label as rdfs:comment; the
    # OPTIONAL is unfiltered (a FILTER/VALUES on ?db inside it is slow or empty
    # on QLever) -- shaping keeps labels for SIGNATURE_XREF_DATABASES only.
    return f"""{prefix_block()}
SELECT ?db ?database ?xref ?name
WHERE {{
  uniprotkb:{acc} rdfs:seeAlso ?xref .
  ?xref up:database ?db .
{db_filter}  OPTIONAL {{ ?xref rdfs:comment ?name }}
  BIND(REPLACE(STR(?db), "^.*/", "") AS ?database)
}}
ORDER BY ?database
LIMIT {XREF_ROW_CAP}"""


def protein_go_terms(accession: str) -> str:
    """Build a SELECT for Gene Ontology annotations with ECO evidence.

    Evidence is reified: a statement (subject=entry, predicate=up:classifiedWith,
    object=?go) carries ``up:attribution``/``up:evidence`` to an ECO IRI. The
    evidence join is OPTIONAL so terms without a statement still appear.

    NOTE: aggregation is done in Python (``shape_go_terms``), NOT via SPARQL
    GROUP_CONCAT. A ``GROUP_CONCAT(DISTINCT ?eco)`` over this reified OPTIONAL
    returns empty on QLever (verified live on P04637: GROUP BY drops the
    evidence) — a sharp edge. One row per (term, evidence) is emitted instead;
    the row count stays small (P04637: 216 rows / 173 terms).

    GO annotations are entry-level: an isoform accession is normalised to the base
    entry (F1-twin — the isoform IRI carries no ``up:classifiedWith`` GO terms).
    """
    acc = validate_accession(accession).split("-")[0]
    return f"""{prefix_block()}
PREFIX obo: <http://purl.obolibrary.org/obo/>
SELECT ?go ?label ?aspect ?eco
WHERE {{
  uniprotkb:{acc} up:classifiedWith ?go .
  FILTER(STRSTARTS(STR(?go), "http://purl.obolibrary.org/obo/GO_"))
  OPTIONAL {{ ?go rdfs:label ?label }}
  OPTIONAL {{ ?go rdfs:subClassOf ?aspect .
             FILTER(?aspect IN (obo:GO_0008150, obo:GO_0003674, obo:GO_0005575)) }}
  OPTIONAL {{ ?st rdf:subject uniprotkb:{acc} ; rdf:predicate up:classifiedWith ;
                 rdf:object ?go ; up:attribution ?attr . ?attr up:evidence ?eco }}
}}
ORDER BY ?aspect ?label
LIMIT 2000"""


def map_identifiers(accession: str, databases: list[str] | None = None) -> str:
    """Alias of cross-reference retrieval, optionally scoped to databases."""
    return protein_cross_references(accession, databases)
