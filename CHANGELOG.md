# Changelog

All notable changes to uniprot-link are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and the project uses semantic
versioning.

## [Unreleased]

## [6.0.6] - 2026-12-28

### Changed

- Migrated `docker/docker-compose.npm.yml` to GeneFoundry Deploy Contract Standard v1:
  literal project name (`uniprot-link`), unified `${GF_IMAGE:-${UNIPROT_LINK_IMAGE}}`
  image reference, and external proxy network only (dropped single-service internal network).

## [6.0.5] - 2026-12-23

### Fixed

- `get_cross_references` no longer cuts large entries at 2000 rows while reporting `has_more: false`: P0DTD1 returned 26 of its 36 databases with matching wrong `total`/`counts`. The row cap is now 20000 and a result that reaches it reports `has_more: true`.
- `get_protein_features` reports the true total for entries with more than 1000 features (titin, Q8WZ42); it previously reported the 1000-row fetch cap as the total.
- `get_taxon` ranks name matches in the query instead of after an alphabetical `LIMIT 10`, so an exact name such as `Streptococcus` or `Vibrio` is no longer cut off by its substring matches.
- `find_proteins` no longer fails or waits when the speculative unreviewed (TrEMBL) leg times out for a page the reviewed segment already fills, nor when only the optional grand total query fails; the page is returned with `total_count: null`. `reviewed_hint` past the first page now counts the entries on that page.
- `search_sparql_query` reports `truncated` when an explicit `LIMIT` above the server maximum was lowered and the lowered cap was reached.
- An endpoint 403/404/408 and an unreadable HTTP 200 body are reported as `upstream_unavailable` instead of `invalid_input` or `internal`.
- The documented `UNIPROT_LINK_CACHE__SIZE` and `UNIPROT_LINK_CACHE__TTL` settings now take effect; they were ignored.
- The daily live-endpoint workflow is no longer cancelled by its own 20-minute job limit on slow endpoint days, prints per-test progress, and its alias test reads the enveloped payload.

### Changed

- Updated locked dependencies and the CodeQL action.

## [6.0.4] - 2026-12-03

### Added

- Added standardized `_meta.pagination` (`total_count`, `has_more`, `next_cursor`) across paginated protein, variant, GO term, and example query tools while preserving `_meta.next_commands`.

### Fixed

- Added single-flight deduplication for concurrent identical SPARQL queries in `ServiceBase._select_timed` with proper provenance fetch-time recording, and closed the shared SPARQL client on FastAPI lifespan shutdown.

### Changed

- Updated `python:3.14-slim` base image digest and pinned container `app` UID/GID to `999:999` in `docker/Dockerfile`; tightened `.dockerignore` and removed unused `orjson` dependency.
- Updated vendored conformance checks for RFC 3339 UTC-Z timestamps, split CI static checks (`lint-all`) from coverage runs, pinned `uv` cache/version in the conformance workflow, and added workflow timeouts in `security.yml`.

## [6.0.3] - 2026-11-26

### Fixed

- `get_taxon` no longer echoes the caller's `taxon` value in its not-found message (GTS-CORE-TXT-04); the message is fixed text naming the parameter. The same applies to the exact-name taxon lookup and to `get_example_query`'s not-found message, and the unavailable-feature-type message now names only the normalized known key.

## [6.0.2] - 2026-11-26

### Fixed

- `get_protein_features`, `get_protein_variants` and `get_protein_diseases` no longer return more than the default 128 fenced `untrusted_text` objects per result without saying so (GTS-CORE-TXT-03): the emitted list is cut at the ceiling and the response carries `untrusted_text_limit: {truncated: true, ...}` plus the standard `truncated` block. `compact`/`minimal` modes, which drop the fenced prose, are not cut.
- Invalid-input error messages no longer interpolate the caller's value (GTS-CORE-TXT-04): `accession` (all accession tools and `resolve_identifiers`), `databases`, `taxon_id`, `mnemonic`, `ec_number`, `keyword`, `feature_types` and `result_format` now use fixed text naming the parameter and the expected format.

## [6.0.1] - 2026-11-26

### Fixed

- `find_proteins_batch` called with only identifier forms it cannot take (for example `["ENSG00000133703"]`) no longer returns a success with no proteins. Nothing was looked up, so that read as "no such proteins". The call now returns `invalid_input` with `field`, `allowed_values` and the converters in `_meta.next_commands`, as `find_proteins` does (Response-Envelope Standard v1 §2b). A batch with at least one supported item is unchanged: the unsupported items are listed in `unresolved_reasons`.

## [6.0.0] - 2026-11-26

### Changed

- **Breaking:** a successful result carries its payload under `result`
  (`{success, result, _meta}`, Response-Envelope Standard v1) instead of flat next to
  `success`. Error results are unchanged.

### Added

- Provenance on every successful result (Response-Envelope Standard v1.2): `_meta.source`
  (`uniprot`), `_meta.data_version` (`live`: the SPARQL endpoint is queried live) and
  `_meta.retrieved_at` (UTC time of the upstream fetch; a cached result keeps the time of the
  fetch that filled the cache entry).
- `_meta.elapsed_ms` on every result.
- The vendored envelope JSON Schema (genefoundry-envelope v1.2.0) validates every data tool's
  result in the test suite.

## [5.5.0] - 2026-11-20

### Added

- `find_proteins`, `find_proteins_batch` and the accession-taking tools accept `HGNC:<n>` and
  `NCBIGene:<n>`: both are UniProt cross-references, so they resolve in the same single query
  and are echoed as `resolved_from: {input, form: "hgnc_id" | "ncbi_gene_id", resolved_to}`
  (a list on the batch tool).
- `find_proteins_batch` returns `unresolved_reasons` (`not_found` or `unsupported_identifier`
  per unresolved item); the converter call for each unsupported item leads `next_commands`.
- `find_proteins` names `find_proteins_batch` right after its lead sentence.

### Fixed

- A gene given as an Ensembl gene or transcript id, a RefSeq accession, or a bare number that
  names no gene no longer returns an empty success from `find_proteins`, nor an
  `invalid_input` without a converter from the accession-taking tools. The answer is
  `invalid_input` with `field`, `allowed_values`, `hint` and a ready-to-send converter
  (`hgnc_resolve_symbol` / `hgnc_resolve_gene_by_xref`) first in `_meta.next_commands`
  (Envelope Standard 2b, genefoundry-router#343). Ensembl and RefSeq ids are not resolved
  here because UniProt's cross-reference IRIs for them are version-pinned. Forms with no
  guaranteed converter (Ensembl transcript, protein and non-human ids, RefSeq `NG_`/`X?_`,
  a malformed `HGNC:`/`NCBIGene:` id) get the accepted gene forms and no converter call.
- `find_proteins` with a UniProtKB accession that matches no gene name returns
  `invalid_input` pointing at `get_protein` instead of an empty success.
- `resolved_from.resolved_to` is set only when the id names exactly one reviewed entry.
- A bare number that matches a gene name carries a `hint` that it was read as a gene name.
- `HGNC:`/`NCBIGene:` ids take ASCII digits only and leading zeros are dropped.
- `find_proteins_batch` `next_commands` no longer repeat a call or cap the converter calls.

## [5.4.0] - 2026-11-19

### Added

- Accession-taking tools (`get_protein`, `get_protein_sequence`, `get_protein_features`,
  `get_protein_variants`, `get_protein_diseases`, `get_protein_cross_references`,
  `get_protein_go_terms`, `resolve_identifiers`) also accept a human gene symbol (e.g.
  `TP53`). The symbol is shape-validated, resolved through the existing `find_proteins`
  search (exact gene name, reviewed Swiss-Prot, taxon 9606) and echoed as
  `resolved_from: {input, form: "symbol", resolved_to}`. Several reviewed matches return
  `ambiguous_query` with typed `candidates` (accession, mnemonic, name) and
  `next_commands`; none returns `not_found` pointing at `find_proteins`. Accession input
  is unchanged (Envelope Standard 2b, genefoundry-router#319).

## [5.3.1] - 2026-11-19

- Tool descriptions lead with what each tool returns (D1, Tool-Schema Documentation v1.1).

## [5.3.0] - 2026-11-19

### Added

- `get_protein_cross_references` / `map_identifiers` return `entry_names`
  (`{db: {id: name}}`) for protein-family/domain signature databases (InterPro, Pfam,
  PANTHER, SMART, PROSITE, CDD, Gene3D, SUPFAM, ...), read from the same SPARQL query, so
  an id such as `IPR024310` arrives as "NUT family" instead of a bare code (omitted in
  `minimal`). Ids are now deduplicated (#126).
- `get_protein_features` adds `signature_domain_hint` (InterPro/Pfam signatures with names
  plus a ready-to-call `get_protein_cross_references` suggestion, also surfaced as the
  first `next_commands` step) when domain-type features were in scope but no curated
  `domain`/`repeat`/`zinc_finger` feature exists, so "no Domain feature" no longer reads
  as "no domain" (#126).

## [5.2.0] - 2026-11-18

### Changed

- Upgrade FastMCP 3.4 → 4.2.2 and MCP SDK 1.x → 2.x; supports the 2026-07-28 sessionless
  protocol era alongside the legacy handshake.
- Not-found reflection guard Layer 3 ported to the SDK 2 low-level handler API
  (`get_request_handler` / `add_request_handler`); resource/prompt dispatch failures now
  raise `MCPError(INVALID_PARAMS)` so callers keep getting `-32602` (SDK 2 maps a plain
  exception to code 0).

### Security

- Strip the caller-supplied method name SDK 2 echoes in the `METHOD_NOT_FOUND` error `data`
  (both protocol eras); scrub `mcp.server.runner` dropped-frame / unknown-notification log
  lines that would echo caller input.

## [5.1.13] - 2026-11-13

### Changed

- Release built with genefoundry-router v0.10.17 reusable workflows (recovery/attestation fixes).
- CI: re-pin the reusable container CI/release workflows to genefoundry-router v0.10.17 (`2cd86e3`), picking up the release recovery-path platform fix (v0.10.14), `validate-config` applying the evidence assembler's data predicate (v0.10.16), and recovery attestation verification, the GHCR tag race and partial-rerun evidence lookup fixes (v0.10.17).

## [5.1.12] - 2026-11-11

### Security

- Fleet dependency sweep: fastmcp / fastmcp-slim 3.4.7 -> 3.4.11 (floor `>=3.4.10`) and
  opentelemetry-api 1.44.0 -> 1.45.2 (Dependabot alerts 20, 21, 22); full `uv lock --upgrade`;
  GitHub Actions pins bumped (setup-python v7.1.0, setup-uv v10.3.3, codeql-action v4.39.1).

## [5.1.11] - 2026-10-28

### Fixed

- Re-release of 5.1.10: pin the router reusable workflows to genefoundry-router v0.10.10, whose
  refreshed control ledger lets the container release pass "Enforce fleet release controls" (5.1.10 was
  tagged but never published).

## [5.1.10] - 2026-10-28

### Security

- Authlib 1.9.1 (CVE-2026-96760 critical, CVE-2026-114615/114616 high) and dnspython 2.9.0
  (CVE-2026-114605 high); both transitive, lock-only bump.

## [5.1.9] - 2026-10-20

### Security

- certifi 2026.10.19: drops emSign root CAs whose intermediate CA keys were compromised (critical).

### Changed

- Unify on Python 3.14 (requires-python, tooling, CI single-version matrix, router reusable workflows v0.10.5); Dependabot no longer proposes Python minor jumps.

## [5.1.8] - 2026-10-20

### Security

- Fix MCP Python SDK unbounded session accumulation in the StreamableHTTP transport
  (Dependabot alert: `mcp` < 1.30.0); raise the `mcp[cli]` floor to `>=1.30.0`.

### Changed

- Bump the `mcp` dependency to 1.30.0 and the Python dependency group (fastapi,
  pydantic, pydantic-core, pydantic-settings, mypy, ruff, typer, orjson, librt,
  ast-serialize, typing-inspection).
- Bump GitHub Actions: `astral-sh/setup-uv` v10.3.0, `github/codeql-action` v4.38.3,
  `actions/upload-artifact` v7.0.2; pin the genefoundry-router reusable container
  workflows to v0.10.4.

## [5.1.7] - 2026-10-03

### Changed

- Refresh the advertised UniProt SPARQL release and named-graph counts to the
  verified 2026_03 endpoint snapshot.

## [5.1.6] - 2026-10-03

- Update FastAPI and pytest-mock to the current dependency releases.

## [5.1.5] - 2026-10-03

### Security

- Refresh targeted dependency security updates, including PyJWT, and pin reusable container workflows to the verified router v0.9.3 source.

### Changed

- Refresh the digest-pinned Python 3.14 slim base image and update pinned GitHub Actions.

## [5.1.4] - 2026-09-18

### Changed

- Consolidate open Dependabot dependency and GitHub Actions updates:
  - Bump `pydantic` to `>=2.13.5`
  - Bump `typer` to `>=0.27.2`
  - Bump `ruff` to `>=0.16.8`
  - Bump `mypy` to `>=2.3.1`
  - Update `berntpopp/genefoundry-router` reusable workflows to v0.9.1 (`adfc1cf`)
  - Update `astral-sh/setup-uv` to v10.1.0 (`bec219d`)
  - Update `github/codeql-action/{init,analyze}` to v4.38.0 (`b96794f`)
  - Group Dependabot Python and GitHub Actions updates

## [5.1.3] - 2026-09-02

### Changed

- Deploy: declare the image's numeric uid:gid in docker/docker-compose.npm.yml so the fleet
  controller can deploy the service; a guard test keeps `user` out of the release Compose files.

## [5.1.2] - 2026-08-31

### Changed

- Consolidate current runtime/tooling updates, use router container workflows at v0.8.3,
  refresh the pinned Python base image, and make the production server restart persistent.
- README validation now identifies the Git remote, so an isolated Git worktree validates
  the repository badges correctly.
- Upgrade Debian packages during the image build and remove bootstrap `setuptools` from the
  production virtual environment to remediate fixable OpenSSL and packaging-tool findings.

## [5.1.1] - 2026-08-10

Consolidated Dependabot maintenance release. No tool contract, schema, or
response shape changes, so **no router drift-baseline recapture is needed**.

### Changed

- **Both CodeQL phases move together to v4.37.6.** Dependabot split
  `github/codeql-action/init` (#54) and `github/codeql-action/analyze` (#53) into
  two PRs, and CodeQL refuses to run a config written by one version against a
  different version (`Loaded a configuration file for version '4.37.6', but
  running version '4.37.4'`), so neither PR could ever go green on its own. Both
  pins move in the same commit: `f205ea1c` (v4.37.4) → `5595ccaf` (v4.37.6),
  verified by dereferencing the annotated tag object `v4.37.6`.
- **Both reusable container workflows re-pin to `915356ac`.** `_container-ci.yml`
  and `_container-release.yml` move off `d3e0296`, which is two commits behind and
  is no longer what `berntpopp/genefoundry-router`'s `v0.7.4` tag points at — the
  tag was re-pointed to `915356ac` when the fleet drift baseline was recaptured.
  The pin is still reviewed router v0.7.4; it is now the revision the tag names.
- **Runtime and tooling dependencies:** uvicorn 0.52.0 → 0.52.1, typer 0.27.0 →
  0.27.1, fastmcp 3.4.5 → 3.4.6, ruff 0.16.0 → 0.16.2. Ruff resolves one patch
  past the 0.16.1 Dependabot asked for because this repo declares a permissive
  floor with a major cap and `uv lock` takes the newest release inside it; 0.16.2
  is clean on this tree with no source or rule-set changes.
- Declared floors for the four swept packages are raised to the versions
  Dependabot proposed (`uvicorn[standard]>=0.52.1`, `typer>=0.27.1`,
  `fastmcp>=3.4.6`, `ruff>=0.16.1`), matching what merging those PRs would have
  done. The major upper caps are unchanged.

## [5.1.0] - 2026-08-07

Additive protein-search and variant-filter inputs. Existing numeric taxon calls,
unfiltered variant calls, response envelopes, and positional Python service calls
retain their previous behavior.

### Added

- **Protein searches accept organism names as well as positive NCBI taxon ids.**
  `find_proteins` and `find_proteins_batch` now resolve exact common or scientific
  names, including curated names such as `human` and exact long-tail taxonomy
  matches, before building the protein query. Responses disclose the resolved taxon
  id in `_meta.resolved_organism_taxon`; ambiguous or non-exact names return the
  existing structured `invalid_input` envelope with `get_taxon` recovery guidance.
- **`get_protein_variants` accepts optional positive `position_start` and
  `position_end` residue bounds.** One-sided and two-sided intervals use inclusive
  overlap semantics, so an annotation is retained when its end is at or after the
  requested start and its begin is at or before the requested end. Filtered responses
  disclose the accepted bounds and `inclusive_overlap` semantics in `position_range`.

### Changed

- Truncated range-filtered variant responses compute `truncated.total` with the same
  explicit FALDO joins and overlap predicate as the data query. Unfiltered counts keep
  the existing cheap annotation-only query.

## [5.0.2] - 2026-07-30

Python 3.12 → **3.14** for the shipped container and for the interpreter CI executes.
No tool contract, schema, or response shape changes, so **no router drift-baseline
recapture is needed**.

### Changed

- **`docker/Dockerfile` base `python:3.12-slim` → `python:3.14-slim`** (digest
  `cea0e604`, Debian 13.6, CPython 3.14.6) on both the `builder` and `prepared` stages.
  This closes the deferral recorded in 5.0.1. Debian trixie is unchanged, so the
  Dockerfile's exact-hardlink assertion (`/usr/bin/perl` ↔ `/usr/bin/perl5.40.1`) and
  the setuid sweep both still hold — verified by an actual `make docker-build`.
- **CI now executes on the interpreter the image ships**: `python-version` moves
  `3.12` → `3.14` in **both** `ci.yml` and `integration.yml`. This is the substantive
  half of the migration and the reason a bare base bump (Dependabot #36) is not
  sufficient — it would have shipped a 3.14 runtime that no gate had ever run.
  `uv sync --frozen` resolves cleanly on 3.14 from the existing lock, so `uv.lock`
  changes only by the version restamp.
- `container-release.json` needed **no change**: this repo is `data.mode: "none"` with an
  **empty `image_allowlist`**, so it carries none of the interpreter-versioned
  `opt/venv/lib/python3.12/site-packages/…` paths that make a base bump break the OCI
  content inspector elsewhere in the fleet. Verified directly rather than assumed.

### Not changed, deliberately

- **`requires-python` stays `>=3.12`**, and with it ruff's `target-version = "py312"`
  and mypy's `python_version = "3.12"`. Moving the floor to `>=3.14` makes
  **Container CI fail**, and the failure is not fixable from this repo: the pinned
  reusable workflow (`berntpopp/genefoundry-router/.github/workflows/_container-ci.yml`
  @`35f31f3a`) sets up **only Python 3.12** and then runs `uv lock --check` in the caller
  repo. `uv lock --check` (uv 0.8.7) refuses to download an interpreter, so it aborts
  with `No interpreter found for Python >=3.14 in managed installations or search path`.
  Picking up a fix would require re-pinning that workflow, which is out of scope here.
  The floor is a packaging lower bound, not a claim about the tested runtime; the tested
  runtime is 3.14 and matches the image.
- The README **badge** stays at "Python 3.12+": that line is a canonical string
  hardcoded in the fleet-vendored `scripts/check_readme.py` (README Standard v1), so it
  can only move fleet-wide from genefoundry-router's copy.

## [5.0.1] - 2026-07-30

Dependency-and-supply-chain maintenance only. No tool contract, schema, or
response shape changes, so **no router drift-baseline recapture is needed**.

### Added

- **Dependabot coverage (`.github/dependabot.yml`).** This repo had no Dependabot
  config at all. Without one, Dependabot runs *security* updates only — so
  uniprot-link had never received a single **version** update, and the drift
  accumulated precisely where security updates never look: the Docker base digest,
  the pinned Action SHAs, and the CodeQL pin. The config is the fleet-standard
  shape: `uv` and `github-actions` at `/`, `docker` and `docker-compose` at
  `/docker`, weekly Monday, Europe/Berlin, staggered 04:00 / 04:15 / 04:30 / 04:45,
  limit 5, `deps` / `ci` commit prefixes.

### Security

- **Unfroze the CodeQL pin.** `github/codeql-action@ed410739` was never a commit —
  it was the SHA of the *annotated tag object* for `v4` as it stood at v4.35.3.
  Upstream has since re-pointed `v4`, orphaning that object, so no ref matched the
  pin, Dependabot could see no update path, and CodeQL had been running v4.35.3
  indefinitely. Repinned to commit `f205ea1c` (v4.37.4), matching the fleet
  decision shipped in genefoundry-router v0.7.3.
- Refreshed the `python:3.12-slim` base digest `423ed6ab` → `57cd7c3a`
  (Debian 13.5 → 13.6) on both the `builder` and `prepared` stages. Deliberately
  stayed on the 3.12 line: `requires-python`, the ruff/mypy targets, and both CI
  workflows all pin 3.12, and the Dockerfile's hardlink assertion names Debian
  trixie's `perl5.40.1`.

### Changed

- Bumped the pinned Actions, each SHA verified against upstream tag refs with
  annotated-tag dereferencing: `actions/checkout` v7.0.0 → v7.0.1,
  `actions/setup-python` v6 → v7.0.0, `astral-sh/setup-uv` v8.2.0 → v9.0.0.
  `container-security.yml`'s checkout had drifted a whole major behind
  (`df4cb1c` / v6) and now matches the rest.
- Swept 30 locked dependencies (`uv lock --upgrade`), including fastapi
  0.136.3 → 0.141.1, uvicorn 0.49.0 → 0.52.0, mcp 1.28.1 → 1.29.0,
  fastmcp 3.4.4 → 3.4.5, typer 0.26.7 → 0.27.0, ruff 0.15.16 → 0.16.0 and
  mypy 2.1.0 → 2.3.0. Declared floors are unchanged — this repo's convention is a
  permissive floor plus a major upper cap, not a mirror of the lock.
- Declared the ruff rule set with `select` instead of `extend-select`. ruff 0.16
  grows its *implicit default* rule set from 59 to 413 rules, and `extend-select`
  extends whatever ruff defaults to; the explicit list is already a strict superset
  of the pre-0.16 default (E4/E7/E9 + F), so lint policy is byte-identical and no
  longer moves when an upstream default does.

### Fixed

- `services/shaping.py` annotates the `flags` local as `dict[str, Any]`. mypy 2.3
  infers the comprehension key as `Literal[...]` from the literal tuple it iterates,
  and `dict` keys are invariant, so the `{**cleaned, **flags}` merge stopped
  type-checking. No behaviour change.

## [5.0.0] - 2026-07-15

Security fix for the SPARQL operation-guard bypass (#29) plus the fleet MCP
contract-hardening sweep, together. Major because the error-code wire values
change, `find_proteins` now requires `gene_symbol`, and `outputSchema` is dropped.

### Fixed

- **Close the remaining source-level defects from audit #28.**
  `get_protein_features` no longer advertises the impossible `dna_binding` filter:
  UniProt RDF does not expose `DNA_Binding_Annotation` records, so legacy requests
  now receive named `invalid_input` with an upstream-availability hint instead of a
  silent zero. `get_protein_features`, `get_protein_variants`, and
  `get_protein_diseases` now expose opt-in `response_mode=compact|minimal` records
  that omit repeated fenced curator prose and its provenance/hash envelope while
  retaining stable positions or identifiers. Their default remains `standard` to
  preserve existing no-argument output.
- **Record the audit crash/error closure accurately.** The source already contains
  v5.0.0's output-schema removal (the root cause of the default annotation-call
  serialization failure) and the registered-tool dispatch guard that maps any
  remaining raw failure to `internal`, never `not_found`; focused facade regression
  coverage now exercises default feature and variant calls.

### Changed

- Re-vendored the behaviour conformance gate from genefoundry-router `56db958`
  (`docs/conformance/behaviour.py` blob `c69801687`) so live MCP contract checks
  treat not-found example probes as inconclusive and keep empty auxiliary objects from hiding counted rows.

### Security

- **The SPARQL operation guard no longer falls open to a no-whitespace leading
  keyword (#29, R-03 / F-08 residual).** `_leading_token` split the query on
  whitespace, so `SELECT*{...}` tokenised as `SELECT*{?s` and matched neither the
  read-op set nor the write/graph set — defeating the auto-LIMIT injection, the
  `SERVICE`-federation reject, and the `CONSTRUCT`/`DESCRIBE` reject all at once.
  The keyword is now extracted on a real **token boundary** (`^\s*[A-Za-z]+`, skipping
  a leading BOM / zero-width / Unicode-whitespace run) against the comment/string/IRI
  blanked view, so `SELECT*` → `SELECT` and `CONSTRUCT{` → `CONSTRUCT`. The
  `SERVICE` reject now runs for read-form **and unknown** queries (**fail-closed**):
  a query the guard cannot classify can no longer fall through to execute while
  carrying a federation clause. Bounded before by the #16/#17 caps, so contained,
  but the advertised `search_sparql_query` contract is now actually enforced. This
  changes no MCP tool contract (name/description/schema/annotations), so **no router
  drift-baseline recapture** is needed for it.
- **A `#` comment now terminates on CR as well as LF** (`_blank_noncode`, SPARQL 1.1
  §19.4). It previously stopped only on `\n`, so a lone `\r` (`# c\rSELECT*{ SERVICE
  … }`) blanked the whole tail in the guard's view while the endpoint still executed
  it after the CR — the same operation-guard desync, via a carriage return. Re-audited
  the blanker against block-comment, `SER/**/VICE`, literal/IRI-decoy, and preamble-CR
  vectors.

### Changed (breaking)

- **`error_code` is closed to the fleet six-value enum** (Response-Envelope v1):
  `invalid_input`, `not_found`, `ambiguous_query`, `upstream_unavailable`,
  `rate_limited`, `internal`. UniProt's finer codes map onto it —
  `query_syntax_error` and `limit_exceeded` → `invalid_input`, `query_timeout` →
  `upstream_unavailable`, `internal_error` → `internal`. A client branching on the
  old codes must update.
- **`find_proteins` now requires `gene_symbol`.** Its schema previously advertised
  every filter as optional while the runtime refused an anchorless call — a schema
  more permissive than the runtime (the harmful direction). It is now a gene-centric
  search; EC-only, keyword-only, mnemonic-only, and organism-only searches move to
  `search_sparql_query` / `search_example_queries` (the documented escape hatches).
- **`outputSchema` is suppressed on every tool** (Tool-Surface Budget v1). It was
  ~39% of the advertised surface (8,578t → 5,595t), is optional in MCP, and no model
  reads it. `structuredContent` is unaffected — FastMCP still emits it for every dict
  envelope — and this also removed a latent bug where a null `query_text` failed the
  declared output schema and the not-found backstop masked it as "tool not available".

### Fixed

- **Every error envelope now sets MCP `isError: true`** (Response-Envelope v1). A
  returned dict envelope (`success:false`) was wrapped by FastMCP with
  `isError:false`, so a client branching on `isError` saw the failure as a
  successful call. The dispatch middleware now promotes any error envelope, and the
  arg-validation and unknown-tool results set it directly.
- **`get_protein_cross_references` / `resolve_identifiers` at `response_mode=minimal`
  no longer discard the id collection** — the ids ARE the stable identifiers minimal
  must retain — and a capped view now declares `has_more` so a partial page is never
  read as complete.
- **`find_proteins` rejects a malformed `mnemonic` or `keyword`** with a named
  `invalid_input` instead of splicing it into the query to silently match nothing.
- **`find_proteins` rejects a blank/whitespace `gene_symbol`** (named `gene_symbol`)
  instead of splicing an empty `prefLabel` that matched nothing with `success:true`.
- **The not-found backstop no longer masks a KNOWN tool's dispatch fault as
  `not_found`.** A registered tool whose raw dispatch raised now returns `internal`
  (name never reflected); only a genuinely unknown name gets `not_found` — masking a
  real tool as not_found told the model the tool did not exist.
- **`error_code` is clamped to the closed enum at the emit boundary**, so a stray
  value can never reach the wire; discovery/instructions advertise the full six-value
  enum and no longer claim tools publish `outputSchema`.

### Documentation

- Every input property already carried a description; every **required** and
  **array** parameter now also carries `examples`, and the `feature_types` closed
  vocabulary is declared as a schema enum (Tool-Schema Documentation v1). This makes
  the fleet behaviour gate report **0 UNGATED** tools.
- `FastMCP(dereference_schemas=False)` (surface amplifier off).
- Vendored the Behaviour Conformance v1 gate (`tests/conformance/behaviour.py` +
  `test_behaviour_v1.py`, byte-identical from the router) and wired the behaviour
  probe into `conformance.yml`. The gate is CONFORMANT: 0 fail, 0 UNGATED.

## [4.0.3] - 2026-07-14

### Changed

- **The NPM deployment pulls the released image instead of building from source.**
  `docker/docker-compose.npm.yml` carried `build:`, so a deploy rebuilt the image on the
  server even though CI had already published an attested, digest-addressable image to
  GHCR — the released image was never consumed. It now requires `UNIPROT_LINK_IMAGE`
  pinned to a digest and fails closed when it is unset. Nothing else in the overlay
  changed: `container_name` (NPM routes to it), the Compose project name, the healthcheck,
  networks and tmpfs are all preserved, so the deployed topology is untouched.

## [4.0.2] - 2026-07-13

### Fixed

- Re-pin the reusable container CI and container release callers to the corrected
  GeneFoundry container release standard, which fixes latent defects in the shared
  release pipeline (notably GHCR authentication before the version alias is
  pushed). No runtime behaviour change. Research use only.

## [4.0.1] - 2026-07-13

### Added

- Adopt the GeneFoundry container release standard with SHA-pinned reusable
  container CI/release callers, release metadata, digest-only production Compose,
  and complete OCI image labels. Research use only.

## [4.0.0] - 2026-07-12

### Changed (BREAKING)

- `search_sparql_query` now permits only the documented read-only SPARQL query
  forms and output formats. Federated (`SERVICE`) queries and unbounded or
  policy-disallowed query shapes are rejected before execution; redirects are
  followed only through approved UniProt endpoints and stop at the configured
  redirect limit. Clients relying on previously accepted federated SPARQL,
  disallowed query forms, or unsupported result formats must reformulate their
  requests.

### Security

- Bound SPARQL request execution, apply HTTP Policy v1 outbound URL and
  redirect controls, and keep policy failures in the typed error envelope.

## [3.0.2] - 2026-07-11

### Security

- **Guard the FastMCP-core not-found reflection surface (Response-Envelope
  Standard v1.1 §Error-message sanitation fast-follow).** FastMCP core reflects the
  caller's OWN requested tool name / resource URI / prompt name -- and any
  control/zero-width/bidi/NUL code points it carries -- back to the caller and to
  framework logs (at DEBUG as well as WARNING) BEFORE this project's middleware runs.
  A new `uniprot_link/mcp/notfound_guard.py` closes it with fixed, input-free
  constants only (never interpolating the requested name/URI):
  - Layer 1 `on_call_tool` registry preflight: an unknown tool returns a fixed,
    name-free `not_found` envelope (both `structured_content` and the TextContent
    mirror; `_meta.tool` is never the caller-supplied name).
  - Layer 2 `on_read_resource` boundary: any read failure re-raises a fixed URI-free
    `ResourceError` (never `str(exc)`).
  - Layer 3 protocol backstop: wraps the raw CallTool/ReadResource/GetPrompt handlers
    as the outermost layer -- covers the unknown-tool *return* path and the
    unknown-**prompt** echo (`Unknown prompt: '<name>'`).
  - Layer 5 validation-log scrub filter: neutralizes the FastMCP-core / MCP-SDK
    records that echo the caller name/URI on their own (non-propagating) loggers and
    handlers at any level.
  Caller self-reflection surface (lower-risk than upstream injection); no success or
  error-envelope schema changed. Research use only.

## [3.0.1] - 2026-07-11

### Security

- **Defense in depth (error-path text):** caller-visible error messages are
  sanitized of control/zero-width/bidi/NUL code points, the arg-validation field
  name is sanitized, obsolete-entry replacement accessions are validated (invalid
  values omitted so upstream text can't become a recovery argument), and the
  QLever 400 body is no longer echoed. Research use only.

## [3.0.0] - 2026-07-11

### Changed

- **BREAKING: fence every UniProtKB `rdfs:comment` free-text surface as the
  Response-Envelope Standard v1.1 `untrusted_text` object.** Each externally
  sourced comment literal is now emitted as a typed object
  (`kind`/`text`/`provenance`/`raw_sha256`) instead of a bare string, so a
  downstream host can never confuse retrieved curator prose with instructions:
  - `get_protein` `/function`
  - `get_protein_features` `/features/*/description`
  - `get_protein_variants` `/variants/*/description`
  - `get_protein_diseases` `/diseases/*/involvement` **and**
    `/diseases/*/definition` (the disease vocabulary's own clinical comment)
  - `search_example_queries` `/examples/*/description` **and**
    `get_example_query` `/description` (curated SPARQL-example comments)
  - `search_sparql_query` — this power tool returns ARBITRARY upstream text, so
    **every string cell** of a SELECT result (`/rows/*/<var>`) and the raw
    CSV/RDF/XML/turtle **`/data`** blob are now fenced as `untrusted_text`
    objects (`record_id` = executed-query hash + row/binding position).
    Numeric/boolean cells and the ASK `boolean` pass through unchanged.

  The nested-array output schemas (`features[]`/`variants[]`/`diseases[]`/
  `examples[]`) declare the `untrusted_text` object (with the `kind` const) in
  their `items`; `search_sparql_query`'s `rows` items declare each cell as the
  fenced object or a numeric/boolean scalar, and `data` as the fenced object —
  so the typed literal is visible to schema-aware clients, not only at the top
  level. The example `query` text (executable SPARQL, not prose) and controlled
  labels/names (protein names, disease/GO labels) are intentionally left as
  plain strings. A present-but-empty upstream literal (`""`) is fenced too — it
  becomes the typed object with `text: ""` and its digest, never a bare `""`
  that would contradict the schema; only an absent field stays `null`. Consumers
  that read any fenced field as a plain string must update to read `.text` from
  the typed object. Defense in depth; research use only, not clinical decision
  support.

- Exceeding a Response-Envelope v1.1 untrusted-text ceiling now surfaces as an
  explicit typed `error_code: "limit_exceeded"` envelope (recovery
  `reformulate_input`), never a masked generic `internal_error`. The
  object-count ceiling is the tool's real result cap: single-record tools use
  the default 128; the uncapped embedded lists (`features`/`variants`/
  `diseases`) use a generous 10000 so a legitimately large protein never
  errors; `search_example_queries` uses its 126-entry catalog cap;
  `search_sparql_query` pins the count ceiling to the 8 MiB byte-total so a
  large SELECT is bounded by bytes, not an arbitrary count. `get_protein_features`
  enforces limits over the **emitted** feature subset (after secondary-structure
  hiding and the display slice), so a hidden/large annotation that is never
  returned cannot raise `limit_exceeded`. The per-object 2 MiB and 8 MiB-total
  byte limits remain the DoS backstop.

### Fixed

- Emit `_meta.unsafe_for_clinical_use: true` on every tool response (success and
  error, all response_modes) per the fleet-wide Response-Envelope Standard v1
  disclaimer decision (2026-07-03). Purely additive: no envelope restructuring,
  no `_meta` key removed. `get_server_capabilities`'s `provenance_policy` /
  `per_call_meta` are updated to document the new key.

## [2.0.4] - 2026-07-11

### Security

- Re-enabled FastMCP 3.4.4 strict Host/Origin protection with configurable
  allowlists.

## [2.0.3] - 2026-07-07

### Security

- **Close a SPARQL IRIREF-injection vector (finding M1).** `escape_literal`
  guards double-quoted string-literal contexts but not `<...>` IRIREF contexts,
  so user input spliced into an IRI — the cross-reference database name
  (`protein_cross_references`) and the curated-example IRI (`get_example_query`)
  — could carry IRI terminators (`>`, whitespace, `{}` …) and break out of the
  `<...>` to inject graph patterns. Both call sites now validate with IRI-aware
  validators (`validate_database_name`, `validate_example_iri`) before the
  splice: a database key is restricted to its real shape and an example IRI must
  be an http(s) IRI with a non-empty host and no SPARQL metacharacters. The
  IRI validator also wraps `urllib.parse.urlsplit`, which itself raises
  `ValueError` on a malformed host such as `http://[`, so every malformed IRI is
  rejected cleanly as `InvalidInputError` instead of surfacing as an unhandled
  error.

### Fixed

- **Loopback-bind the base `docker-compose.yml` host port.** The base compose
  uses Compose long-syntax `ports` (`target`/`published`/`protocol`), which
  publishes the unauthenticated backend on `0.0.0.0`; the short-form
  `127.0.0.1:` prefix trick does not apply. Add `host_ip: 127.0.0.1` so copying
  this file to a server never exposes the backend on the public IP (Docker
  otherwise binds `0.0.0.0` and bypasses the host firewall). Production is
  unaffected — the prod/npm overlays reset `ports` (expose-only, fronted by a
  reverse proxy). A `yaml.safe_load` guard test asserts every published port is
  loopback-bound.

## [2.0.2] - 2026-07-03

### Fixed

- **Single-source the package version.** `uniprot_link.__version__` now derives
  from installed package metadata (`importlib.metadata.version`) instead of a
  hardcoded literal, so `pyproject.toml [project].version` is the one source of
  truth for `__version__`, `/health`, and MCP `serverInfo`.

### Changed

- **MCP `serverInfo.version` now advertises the package version.** The
  `FastMCP(...)` constructor in `uniprot_link/mcp/facade.py` was missing
  `version=`, so `initialize` responses reported the FastMCP framework version
  instead of the `uniprot-link` release. Clients now see the correct package
  version in `serverInfo.version` (matching `/health`).

## [2.0.1] - 2026-06-29

### Security

- Adopt GeneFoundry Container & Deployment Hardening Standard v1: digest-pinned base
  image, new `.dockerignore`, hardened `prod` compose overlay (read-only rootfs,
  `cap_drop: ALL`, `no-new-privileges`, `init`, resource limits, expose-only), CORS no
  longer combines wildcard origins with credentials, and a CI container scan (Trivy) +
  SBOM workflow.

## [2.0.0] - 2026-06-15

Adopts the **GeneFoundry Logging & CLI Standard v1**
([#2](https://github.com/berntpopp/uniprot-link/issues/2)). This is a front-end
(CLI) change: the **MCP tool surface, services, and `/health`/`/mcp` endpoints are
unchanged**, so the `genefoundry-router` gateway is unaffected. Pre-alpha — shipped
as a breaking change with no shims/aliases.

### Changed (BREAKING)

- **CLI migrated from `argparse` to `typer`** (`uniprot_link/cli.py`): a single
  `typer.Typer(no_args_is_help=True)` app with `rich` output and explicit
  commands `serve` / `config` / `health` / `version`. There is **no bare-serve** —
  the server now boots via `uniprot-link serve …`.
- **Single console script** `uniprot-link = "uniprot_link.cli:app"`. The previous
  `uniprot-link = "server:main"` and `uniprot-link-mcp = "mcp_server:main"` entry
  points are removed, along with the root `server.py` and `mcp_server.py`.
- **stdio transport removed** (Streamable HTTP only): dropped from the
  `transport` config Literal, `UnifiedServerManager.start_stdio_server`, the
  Docker image, and the docs. `/mcp` and `/health` are unchanged.

### Confirmed

- `uniprot_link/logging_config.py` confirmed on the fleet **structlog** canon
  (byte-identical to the `mgi-link` reference): `filter_by_level →
  add_logger_name → add_log_level → TimeStamper(iso) → StackInfoRenderer →
  static fields`; JSON in prod / `ConsoleRenderer` in dev via `LOG_FORMAT`.

### Migration

- Replace `python server.py --transport unified …` (or the `uniprot-link` /
  `uniprot-link-mcp` scripts) with **`uniprot-link serve --transport unified …`**.
- The `stdio` transport is gone; connect MCP clients over Streamable HTTP at
  `/mcp` (e.g. `claude mcp add --transport http uniprot-link <url>/mcp`).

## [1.0.0] - 2026-06-15

Adopts the **GeneFoundry Tool-Naming & Normalization Standard v1**
([#1](https://github.com/berntpopp/uniprot-link/issues/1)) ahead of federation
behind the [`genefoundry-router`](https://github.com/berntpopp/genefoundry-router)
MCP gateway. The canonical gateway **namespace token for this server is `uniprot`**
(tools surface as `uniprot_<tool>` once mounted). Leaf tool names stay unprefixed.

### Changed (BREAKING)

- **Tool renames** (no deprecation aliases — drop immediately, per the standard):
  - `run_sparql_query` → **`search_sparql_query`** (`run` is not a canonical verb;
    the tool executes a query and returns rows, so `search` is the closest fit).
  - `map_identifiers` → **`resolve_identifiers`** (`map` is not a canonical verb;
    the tool resolves an accession to its external identifiers).
- **Argument canonicalization** to the fleet canon (`gene_symbol`):
  - `find_proteins` argument `gene` → **`find_proteins(gene_symbol=…)`**.
  - `find_proteins_batch` argument `genes` → **`find_proteins_batch(gene_symbols=…)`**.
  - The legacy `gene` / `genes` (and `gene_name` / `symbol`) names are still
    accepted as **inbound aliases** and transparently normalized + disclosed via
    `_meta.argument_aliases_applied`.

### Migration

- Replace `run_sparql_query` → `search_sparql_query` and `map_identifiers` →
  `resolve_identifiers` at all call sites.
- Prefer `gene_symbol` / `gene_symbols` over `gene` / `genes` (the old names keep
  working as aliases, but the canonical names are reported in signatures and
  capabilities).

### Added

- CI guard `tests/unit/test_tool_names.py` asserting every registered tool name
  matches `^[a-z0-9_]{1,50}$`, starts with a canonical verb
  (`get`/`search`/`list`/`resolve`/`find`/`compare`/`compute`), and does not
  self-prefix the `uniprot` namespace token.
- README documents `serverInfo.name` and the `uniprot` namespace token.

## [0.9.0] - 2026-06-12

Closes every finding (F1–F9 + the untested obsolete path) of the v0.8.0
consumer/tester assessment
([`mcp-assessment-v0.8.0-consumer-tester.md`](docs/mcp-assessment-v0.8.0-consumer-tester.md),
overall **8.0/10**, docked for a silent isoform correctness defect). Each finding
was reproduced live before the fix and re-verified live after; grounded in
2025–2026 MCP best-practice research. Design + plan:
[`docs/superpowers/specs/2026-06-12-v0.9.0-assessment-remediation-design.md`](docs/superpowers/specs/2026-06-12-v0.9.0-assessment-remediation-design.md).

### Fixed

- **Isoform handling is now correct and consistent across the whole
  `get_protein_*` family (F1/F2 — the correctness defect that capped the score).**
  - `get_protein_features` no longer **silently returns 0 features** for an
    isoform accession (e.g. `P05067-2`). The query builders for features,
    cross-references, **and GO terms** (the latter two an untested latent twin)
    now anchor on the base entry like variants/diseases already did. Live:
    `P05067-2` → 12 domain/region features (was 0). (F1)
  - `get_protein_sequence` no longer returns `not_found` for a valid isoform.
    An isoform accession returns **that isoform's specific sequence** (its own
    length + a computed mass, since `up:mass` is canonical-only). This restores
    the cross-tool contract `get_protein(P05067-2)` advertises. (F2)
  - Every entry-level tool now **rejects a typo'd isoform index** (clean
    `not_found`) and, for a valid isoform request, echoes `requested_accession` +
    an `isoform_note` — matching `get_protein`'s model. (F1)
- **`run_sparql_query` reports the true `query_type`** (SELECT/ASK/CONSTRUCT/
  DESCRIBE) for non-JSON serializations, with the serialization in a separate
  `serialization` field — a SELECT projected to CSV is no longer mislabeled
  `RDF/raw`. (F8)
- **`latency_profile` no longer under-states reality.** `get_protein_features`
  and `get_protein_diseases` (measured ~1.6–2.3 s cold) move out of the `fast`
  (0–700 ms) band into a `medium` (700–2500 ms) band; bands now describe the
  query class, not a single number. (F4)

### Added

- **`canonical_only` flag on `get_protein_sequence`** returns just the canonical
  isoform (skips the additional-isoform list) — avoids dumping every isoform's
  full sequence when only the canonical is wanted. Plus a `requested_isoform`
  field on isoform-specific responses. (F7)
- **`reviewed_count` (+ a `reviewed_hint`) on `find_proteins`** discloses how many
  of a (reviewed-first) gene page are Swiss-Prot, so a page dominated by TrEMBL is
  never mistaken for "all there is". (F9)
- **`query`/`q` accepted as aliases for `search_example_queries`'s `text`** — a
  natural wrong guess now succeeds instead of erroring. (F6)
- **Documented `find_proteins` paging** in capabilities `limits`:
  `find_proteins_page_size: 25`, `find_proteins_max_limit: 200`, the cross-ref
  compact id cap, and a note clarifying `default_select_limit` is the
  `run_sparql_query` auto-LIMIT (not the find_proteins page size). (F5)

### Changed

- **`find_proteins` latency** (F3): an exact `mnemonic` anchor is fast-pathed to a
  single bound query (~7.9 s → ~3.9 s live, and the redundant TrEMBL scan is
  gone); the common `offset==0` reviewed-first page now issues its COUNT +
  reviewed-fill + unreviewed-fill **concurrently** (wall-clock = slowest leg, not
  the sum). Semantics (reviewed-first ordering, paging) unchanged.
- The `find_proteins` family moved into `services/service_find.py`
  (`FindProteinsServiceMixin`) to keep modules within the 600-line cap.

### Note

The deployed server runs v0.8.0 until redeployed; these fixes are on disk/branch.

## [0.8.0] - 2026-06-12

Closes every finding (F1–F8 + Part 1) of the v0.7.0 tester assessment
([`mcp-assessment-v0.7.0-tester.md`](docs/mcp-assessment-v0.7.0-tester.md),
overall **8/10**). Research-backed against the MCP spec, Anthropic's tool-writing
and code-execution guidance, FastMCP, and Datadog's production lessons. Targets a
re-rated **>9.5/10**. See
[`docs/mcp-assessment-v0.8.0-closure.md`](docs/mcp-assessment-v0.8.0-closure.md).

### Added

- **`find_proteins_batch`** (15th tool): resolve several gene symbols to entries
  in one call, running the lookups **concurrently** so N genes cost ~one cold
  round-trip instead of N sequential ones. Returns `by_gene`, a gene-tagged flat
  `proteins` list, `resolved_genes`, and `unresolved_genes` (no silent empty).
  The canonical "domains for PNKP and NAA10" task drops from ~11 s to ~5 s. (Part 1)
- **Enum value discoverability.** `get_server_capabilities` now carries
  `argument_value_sets` ({tool: {arg: [valid values]}}) so an LLM can pick a valid
  `aspect`/`detail`/`result_format`/`response_mode` before a failed call. (F1)
- **`truncation_contract`** documented in capabilities; the standardized envelope
  is `{returned, total, reason, recovery}`. (F4/F5)

### Changed

- **Invalid enum *value* errors** now list the field's valid **values** with
  "Valid values are listed in allowed_values", instead of the argument **names**
  with the wrong "argument names" wording. Routed through a value-error branch in
  the arg-binding middleware. (F1)
- **`get_protein_cross_references`** with an explicit `databases` filter echoes
  `requested_databases` and flags any name that matched nothing under
  `unmatched_databases` + `database_hint` (with a case-insensitive did-you-mean),
  so a typo'd database no longer reads as a valid "no data" answer. (F2)
- **`get_taxon`** name scan ranks an exact scientific/common-name hit first
  (tagged `match_quality:"exact"`), so `matches[0]` and `next_commands` land on the
  right organism. (F3)
- **Truncation envelope standardized** to `{returned, total, reason, recovery}`
  across `get_protein_features` (true total via fetch-at-cap), `get_protein_go_terms`
  (adds `reason`), `get_protein_variants` and `find_proteins` (exact `total` via a
  cheap COUNT, run only on a full page), and `run_sparql_query` (adds `returned`;
  `total` omitted by design). (F4/F5)
- **`find_proteins(name_contains=)`** matches per word (AND of `CONTAINS`), so
  "polynucleotide kinase" matches "Bifunctional polynucleotide phosphatase/kinase"
  instead of returning zero. Single-word input is unchanged. (F6)
- **`get_protein_features`** hides secondary-structure (helix/strand/turn) by
  default and discloses the count under `excluded_secondary_structure`; pass
  `include_secondary_structure=true` (or name them in `feature_types`) to include
  them — roughly halves the most common feature query's tokens. (Part 1)
- **`get_protein`** echoes `requested_accession` only when it differs from the
  resolved base accession (isoform/redirect); the identical echo is dropped. (F7)
- **`run_sparql_query`** success now carries `_meta.next_commands` like every other
  tool. (F8)

### Internal

- Split `ServiceBase` (cache + execution primitives) into `service_base.py`, the
  `get_taxon` resolver into `service_taxonomy.py`, and the taxon shapers into
  `shaping_taxonomy.py` to keep every module within the 600-line cap.

## [0.4.0] - 2026-06-12

An assessment-driven uplift closing the 12 residual bugs from the v0.3.0
re-assessment plus token-efficiency, latency, and consistency gaps. Targets
>9.5/10 on the LLM-consumer rubric.

### Added

- **Structured output (MCP 2025-06-18).** All 14 tools declare an `output_schema`,
  so clients receive validated `structuredContent` alongside the back-compat
  serialized `TextContent` JSON.
- **GO evidence codes.** `get_protein_go_terms` now returns ECO `evidence` ids and
  mapped GO `evidence_codes` (IDA/IEA/IMP/...) per term, for citation. (Bug 10)
- **Disease definitions.** `get_protein_diseases` returns the clinical `definition`
  (the disease vocabulary's own description) and `mnemonic`, distinct from the
  entry-specific `involvement` note (was a single boilerplate `description`). (Bug 9)
- **`request_id`** on every response `_meta` (success and error) for multi-call
  correlation.
- Structured error fields: `allowed_values`, `field`, `hint` are surfaced as
  top-level keys (never truncated in the message). (Bug 2)

### Changed

- **`find_proteins` latency.** Reviewed-first two-phase query with no pre-LIMIT
  global `ORDER BY` (the hotspot); pages are sorted by mnemonic in Python. Broad
  keyword default page drops from ~8.7s toward ~3s; selective anchors stay
  sub-second. (Improvement #3)
- **`get_protein_sequence` compact** returns a first/last-30-residue
  `sequence_preview` (not the full string); use `standard`/`full` for the complete
  sequence. (Bug 6)
- **Token diet.** Per-call `_meta` drops the static `endpoint`; `next_commands`
  trimmed to the top 2 and made content-aware (a zero-count tool points home).
- `get_taxon` by-name now reports `elapsed_ms`/`cached`, includes `rank`, and emits
  `next_commands` (id detail + protein search). (Bug 5)
- Every error envelope now carries `next_commands` (default recovery when no
  explicit fallback). (Bug 3)
- `search_example_queries` de-duplicates example ids and ranks UniProt-native
  examples above federated (Rhea) ones. (Bug 12)

### Fixed

- **`feature_types` round-trip.** The registry now includes the range-bearing
  classes the dump also emits (`natural_variant`, `alternative_sequence`,
  `sequence_conflict`); every returned `type` re-filters successfully. Unmapped
  classes surface as `_unmapped:<Class>` rather than a friendly key the filter
  would reject. (Bug 1)
- Accession validation uses the official UniProtKB grammar, so malformed input
  (e.g. `999999`) fails locally as `invalid_input` instead of round-tripping for a
  404. (Bug 7)
- `get_protein` not-found recovery no longer replays a non-gene accession as the
  then-current `gene` argument to `find_proteins`. (Bug 8)
- `find_proteins` anchor hint names the real tool `run_sparql_query` (was
  `sparql_query`). (Bug 4)
- `run_sparql_query` empty-body 400s return a cause-oriented hint. (Bug 11)

### Internal

- `services/queries.py` split into a package (`validation`, `proteins`,
  `taxonomy`, `examples`) to stay under the 600-line module cap.

## [0.3.0] - 2026-06-12

### Added

- `get_protein_variants` now returns the `wild_type` residue, a `variant_type`
  (`substitution` | `other`), and an HGVS-style `notation` (e.g. `L176F`) for
  simple substitutions — so amino-acid changes are constructible without a
  separate sequence fetch. Empty `substitution` (deletion/complex) is made
  explicit via `variant_type: "other"` instead of a bare empty string.
- Deployment-freshness guard: `get_server_capabilities` and `/health` now carry a
  `build` stamp (version, git sha, build time); `scripts/check_deployed_version.py`
  gates a release on the deployed version matching the source.
- `run_sparql_query` syntax errors now include a `search_example_queries`
  recovery `next_command`.

### Changed

- `map_identifiers` defaults to a curated set of primary id-mapping databases
  (PDB, Ensembl, RefSeq, HGNC, ...) so it is genuinely a focused, smaller view
  than `get_protein_cross_references`; pass `databases` to override.

## [0.2.0] - 2026-06-11

A correctness and ergonomics milestone: 15 fixes across the typed protein and
taxonomy tools, plus a server-wide `response_mode` knob and a universal chaining
and not-found contract.

### Fixed

- `get_taxon` now returns the correct DIRECT parent (previously an arbitrary
  ancestor) and an ordered lineage from species up to root, each entry an object
  with `taxon_id` / `scientific_name` / `rank`.
- `get_protein_go_terms` groups annotations into real
  `biological_process` / `molecular_function` / `cellular_component` aspects
  (previously every term landed under `unknown`).
- `get_protein_features` with `feature_types=["domain"]` now matches the
  coordinate-bearing `Domain_Extent` class, and each returned `type` round-trips
  to the filter vocabulary.
- `get_protein_variants` now populates structured `diseases` (via
  `skos:related`).
- `get_protein` returns `not_found` for a nonexistent accession (previously
  `success: true` with an empty body).
- Unified `not_found` handling across all `get_protein*` tools.
- `run_sparql_query` rejects write/UPDATE queries as `invalid_input` (previously
  surfaced as `internal_error`).

### Added

- `response_mode` (`minimal` | `compact` | `standard` | `full`, default
  `compact`) on `get_protein`, `get_protein_sequence`,
  `get_protein_cross_references`, and `map_identifiers`.
- `disease_associated_only` option on `get_protein_variants`, plus `dbsnp`
  rsIDs and a `truncated` block.
- MIM id surfaced on `get_protein_diseases`.
- `elapsed_ms` and `cached` on typed-tool payloads.
- Universal `_meta.next_commands` on every tool, on success AND error.
- `filter_hint` echoing accepted keys when a `get_protein_features` filter
  matches nothing.
- Fuzzy multi-word example-query search.
- Capabilities advertise `response_modes`, `default_response_mode`, `read_only`,
  and a `not_found_contract`.

### Changed

- Compact provenance: short `citation` (DOI) inline; the full citation lives in
  capabilities and `uniprot://citation`.
- Cross-reference and mapped ids are short by default; `response_mode=full`
  restores raw IRIs.
- `get_taxon` lineage is now a list of objects instead of bare ids.
- `get_protein_sequence` no longer duplicates the canonical isoform inside the
  `isoforms` list; `minimal` mode returns metadata only.

### Performance

- `get_protein_features` with a `feature_types` filter binds `?type` via
  `VALUES` instead of `FILTER(?type IN …)`, a bound join that is ~5x faster on
  QLever (e.g. a single domain filter dropped from ~11s to ~2s).
- `find_proteins` no longer leads with a redundant `?protein a up:Protein`
  triple (a 48-billion-triple scan); the required mnemonic/organism joins
  already imply protein-hood.
- An unknown `feature_types` value now lists the accepted keys inline in the
  error, so an agent self-corrects without a capabilities round trip.

## [0.1.0] - 2026-06-11

### Added

- Initial release: an MCP + FastAPI server wrapping the UniProt SPARQL endpoint
  (`https://sparql.uniprot.org/sparql`, release 2026_01, QLever engine).
- **14 MCP tools**:
  - Discovery: `get_server_capabilities`.
  - SPARQL: `run_sparql_query` (SELECT/ASK/CONSTRUCT/DESCRIBE, federation,
    auto-LIMIT, 7 result formats), `search_example_queries`, `get_example_query`
    (backed by UniProt's 126 curated examples in the `sparql-examples` graph).
  - Proteins: `find_proteins`, `get_protein`, `get_protein_sequence`,
    `get_protein_features`, `get_protein_variants`, `get_protein_diseases`,
    `get_protein_cross_references`, `get_protein_go_terms`, `map_identifiers`.
  - Taxonomy: `get_taxon`.
- **Discovery resources**: `uniprot://capabilities`, `uniprot://usage`,
  `uniprot://reference`, `uniprot://prefixes`, `uniprot://research-use`,
  `uniprot://citation`.
- Structured response envelope (`success`/`_meta`/`next_commands`) and error
  taxonomy (`invalid_input`, `not_found`, `query_syntax_error`, `query_timeout`,
  `rate_limited`, `upstream_unavailable`, `internal_error`).
- Async SPARQL client with token-bucket rate limiting, retries, format
  negotiation, and a contact-email User-Agent per UniProt etiquette.
- Three transports (unified / http / stdio), Docker image, Makefile, 600-LOC
  per-file budget, and a unit + live-integration test suite.

### Notes

- Query builders are tuned for QLever's timeout characteristics (bound joins
  over OPTIONAL property paths, aggregation isolated in sub-SELECTs, app-side
  sorting). See `AGENTS.md` and `research/verify_queries.py`.
