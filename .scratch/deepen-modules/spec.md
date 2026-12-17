# Spec: Deepen code-graph's modules

Status: resolved

Source: architecture review of 2026-12-16 (`/improve-codebase-architecture`), candidates 01–06, all accepted.

## Problem Statement

code-graph works, but its structure makes it harder to change safely than it should be:

- Opening a graph is policy the CLI reimplements by hand: it parses graph.json itself, validates the meta block, decides whether to rebuild, and derives the project root a second time. One real bug comes out of this: when `--graph` points at a file not named `graph.json`, every stale run rebuilds into a sibling `graph.json` and the file actually read is never refreshed, so every later run rebuilds again.
- Turning a user-supplied name into one node is split across three modules (resolution tiers in the graph module, kind filtering / ambiguity / near-miss messages in the CLI, near-miss scoring borrowed from the query module). None of the ambiguity or no-match behaviour is tested, and it can only be reached through the CLI.
- The Graph is a shallow index. Every query re-filters raw edge dicts by relation string, and the relation names, node kinds and the external-id prefix are spelled out as bare strings across the extract, graph and query modules and the tests.
- The extraction driver is one long function mixing file→module-id mapping, module-index registration, parsing, and seven edge rules. One of those rules (calls supersede references) depends on loop order, and the module-id collision fallback is untested and produces a module whose label is `py`.
- The resolver passes positional tagged tuples (`("sym", …)`, `("def", …)`) and reads them through index chains; the same "is this a symbol of kind X" question is written three different ways.
- Every resolver method takes a `depth` argument that each caller must remember to increment, keep, or hardcode.

For a maintainer this means bugs hide between modules, tests can only reach most behaviour through on-disk builds or `main()` + `SystemExit`, and reading any one concept requires bouncing between files.

## Solution

Six deepenings, each keeping user-visible behaviour identical except for the two bug fixes called out below:

1. **The graph module owns opening a fresh graph.** One interface takes an optional explicit graph file and a refresh flag and returns a ready Graph, or fails with a specific reason. Refreshing always rewrites the file that was opened.
2. **One name lookup.** One interface takes a name and an optional node kind and returns exactly one node id, or fails with a "not found" carrying the closest matches or an "ambiguous" carrying the ranked candidates.
3. **The Graph answers edge questions and owns the vocabulary.** Queries ask the Graph for a node's edges by relation and direction, and for a module's members, instead of filtering dicts. Relation names, node kinds and the external-id prefix are defined once and shared by extraction, graph and queries.
4. **The extraction driver reads as index → parse → emit edges.** The module index registers its own names; each edge rule reads on its own; calls superseding references is an explicit rule, not a consequence of loop order.
5. **Bindings and refs become small named types** carrying the checks the resolver keeps repeating.
6. **The resolver's recursion budget is internal.** Callers of the resolver pass an expression and a context, never a depth.

graph.json's format does not change and the schema version is not bumped.

## User Stories

1. As an agent using code-graph, I want `code-graph callers NAME` to keep printing exactly what it prints today, so that my existing prompts and parsing keep working.
2. As an agent using code-graph with `--graph path/to/custom.json`, I want a stale graph to be rebuilt into that same file, so that I stop paying a full rebuild on every query.
3. As an agent, I want the "graph is out of date, rebuilding..." notice to keep appearing on stderr when a rebuild happens, so that I can tell why a query was slow.
4. As an agent, I want a graph written by upstream graphify to still be refused rather than overwritten, so that I never lose a graph I didn't ask code-graph to replace.
5. As an agent running with `--no-refresh`, I want an old-schema graph to still be refused with the same message, so that I am told to rebuild instead of getting wrong answers.
6. As an agent, I want the same message when no graph exists here or above, so that I know to run `code-graph build`.
7. As an agent, I want an unreadable or corrupt graph file to keep producing a clear "cannot read" message, so that I can fix or rebuild it.
8. As an agent, I want an ambiguous name to keep listing the matching ids, so that I can pick one and retry.
9. As an agent, I want a name with no match to keep listing the closest nodes, so that I can correct a typo without a separate search.
10. As an agent running `code-graph outline FILE`, I want only module matches to count, as today, so that a function sharing the file's name doesn't hijack the lookup.
11. As an agent, I want every name form the README documents (full id, dotted suffix, bare name, `path/to/file.py`, `file.py:name`) to resolve exactly as before, so that the README stays true.
12. As an agent, I want `search`, `explain`, `callers`, `callees`, `affected`, `path` and `outline` output to be byte-identical before and after this work, so that nothing downstream notices the refactor.
13. As a code-graph maintainer, I want opening a graph to be one call with named failure reasons, so that I can test refresh, schema and foreign-file rules without running the CLI.
14. As a code-graph maintainer, I want the project root of a graph derived in exactly one place, so that a fix to root handling applies everywhere.
15. As a code-graph maintainer, I want the CLI to contain only argument parsing and message printing, so that policy changes never need CLI edits.
16. As a code-graph maintainer, I want name lookup tested directly, including ambiguity, kind filtering and near-miss ranking, so that its rules are pinned down.
17. As a code-graph maintainer, I want query functions to only ever receive ids that name lookup produced, so that an unknown id can't surface as a raw KeyError.
18. As a code-graph maintainer, I want to rename or add a relation in one place, so that extraction, the Graph and queries can't drift apart.
19. As a code-graph maintainer, I want queries to ask the Graph "edges of X by relation and direction", so that each query reads as what it means rather than as list comprehensions over dicts.
20. As a code-graph maintainer, I want "members of a module" answered by the Graph, so that outline doesn't encode id dot-depth and file-matching rules itself.
21. As a code-graph maintainer, I want the extraction driver to read as three steps, so that I can find where a given edge is produced in seconds.
22. As a code-graph maintainer, I want the module index to register its own suffix and canonical names, so that the index is not shallow and its rules live with it.
23. As a code-graph maintainer, I want the "calls supersede references" rule stated explicitly, so that reordering the edge loop can't silently change the graph.
24. As a code-graph maintainer, I want the module-id collision case (two files mapping to one module id) covered by a test, so that its behaviour is deliberate.
25. As a code-graph maintainer, I want a colliding module's label to be its real module name rather than `py`, so that search and outline show something meaningful.
26. As a code-graph maintainer, I want binding entries and resolved refs to be named types, so that I read `ref.class_named()`-style questions instead of `ref[0] == "sym" and …[1]`.
27. As a code-graph maintainer, I want "is this ref a code target" and "which class does this ref name" answered once each, so that the three divergent copies disappear.
28. As a code-graph maintainer, I want the resolver's callers to never pass a depth, so that forgetting `+ 1` can't cause a wrong or non-terminating resolution.
29. As a code-graph maintainer, I want resolution results to stay independent of file order, so that the guarantee the per-depth memo provides today survives the refactor.
30. As a code-graph maintainer, I want a regression test for a long alias chain before the resolver is touched, so that the current budget behaviour is pinned down.
31. As a code-graph maintainer, I want a golden graph.json comparison, so that any refactor that changes extraction output fails loudly.
32. As a contributor, I want the package to stay Python 3.10-compatible, so that it runs on every Python the README promises.
33. As a contributor, I want each deepening to land as its own green change, so that review and bisecting stay easy.
34. As a future architecture reviewer, I want any candidate that turned out impossible recorded as an ADR, so that it isn't re-suggested.

## Implementation Decisions

**Graph opening (candidate 01)**
- The graph module exposes one "open" interface: inputs are an optional explicit graph file (otherwise the nearest `code-graph-out/graph.json` at or above the working directory) and whether refresh is allowed. Output is a Graph.
- Failure reasons are distinct exception types (or one type with a reason): no graph found, unreadable, foreign (not written by code-graph), old schema with refresh disabled. Each carries the path. The CLI maps each to today's exact message.
- When refreshing, the graph is rebuilt **into the file that was opened**, whatever its name. Building therefore accepts an output file, not only an output directory. `code-graph build --out DIR` keeps writing `DIR/graph.json`.
- The open interface reports that a rebuild happened (callback or return flag; the graph module never prints). The CLI prints the existing stderr notice.
- The project root of a graph is derived from its meta block in exactly one place.
- The existing shallow load helper is folded into open or removed.
- Staleness rules (added, removed or modified `.py` files, or schema mismatch) are unchanged.

**Name lookup (candidate 02)**
- One lookup interface: name + optional node kind → exactly one node id. It raises "not found" carrying up to 8 closest ids, or "ambiguous" carrying the ranked candidate ids (the CLI shows up to 20, as today).
- Resolution tiers and ranking are unchanged: exact id → `file.py:name` → path/`.py` → dotted suffix → case-insensitive label; ties ranked by non-`contains` degree, then id.
- Near-miss scoring lives with lookup; the `search` command reuses the same scoring, so the CLI no longer calls into queries to build error messages.
- Query functions accept node ids only, and are only called with ids produced by lookup.

**Graph edge questions and vocabulary (candidate 03)**
- Relation names, node kinds and the external-id prefix are defined once, in a vocabulary module or section that extraction, the Graph and queries all import. Plain string constants (or a `str`-mixin enum) so graph.json serialises identically; no `StrEnum` (3.11+).
- The Graph gains a small question set: edges of a node filtered by relations and direction; members of a module; whether a node is external. Queries use these instead of reading the adjacency dicts and comparing relation strings.
- Node and edge records stay plain dicts (they are graph.json's shape); only the questions asked of them move.
- Display concerns (relation labels, line formatting) stay in the query module.

**Extraction driver (candidate 04)**
- The driver is three steps: build the module index from the file list, parse each file into scopes, emit edges.
- The module index owns registering its suffix and canonical names (today done by the driver).
- Each edge relation is produced by its own rule. "A call edge supersedes a reference edge between the same pair" is an explicit rule applied regardless of the order rules run in.
- Module-id collision keeps the path-based fallback id, but the module's label becomes the module's real last name part instead of `py`. This is the only intended change in extraction output, and only in the collision case.
- Module ids are settled during parsing, not when the index is built: the collision fallback depends on which ids the already-parsed scopes hold.

**Binding and ref types (candidate 05)**
- Binding entries and resolver refs become small immutable, hashable named types (refs are used in sets and memo keys). Their variants keep today's meaning: bindings def / self / import / value / ann / unknown / none; refs symbol / instance / super / namespace / external.
- The recurring questions ("is a def", "class this ref names", "code target, i.e. a non-module symbol", "self's class") become methods or functions on those types, used everywhere the tuples are indexed today.
- The types are internal to the extract module; nothing outside it changes.

**Resolver budget (candidate 06)**
- The resolver's interface (what the driver and the module index call) takes no depth parameter. Recursion bookkeeping is private to the resolver.
- Results must stay independent of the order lookups run in. Keeping the per-depth memo behind private helpers satisfies this and is the default. A different termination design is allowed only if it keeps that guarantee and the golden comparison stays identical.
- The budget's meaning (recursion steps, about 12 alias hops) is unchanged.

**Sequencing**
- Two independent lanes. Graph lane: 01 → 02 → 03 (all touch the graph module). Extract lane: 05 → 04 and 05 → 06. 03's vocabulary is shared with extraction, so 03 must merge before or alongside 04 without conflicting.
- The golden-snapshot test lands first, before any refactor ticket.

## Testing Decisions

- A good test drives a seam and asserts on observable output (nodes and edges, returned ids, raised failure reasons, printed text), never on internal structures. Tests must survive internal refactors; old tests that poke internals are replaced, not kept alongside.
- **Seam A, extraction (existing):** write a fixture tree to `tmp_path`, build, assert on nodes and edges. Covers 04, 05, 06 and 03's vocabulary. Prior art: the `project` fixture with parametrised `test_edges` / `test_no_edge`, `test_resolution_does_not_depend_on_file_order`, `test_class_and_function_with_same_name_stay_apart`. New cases: two files mapping to one module id (asserts fallback id and label); a long alias chain within the budget resolving and one past it not resolving; the file-order test also asserts the importer's edge.
- **Seam B, graph module (new):** open and lookup tested directly with `tmp_path` graphs, no `main()`. Covers: refresh rewrites a custom-named graph file (the bug); no graph found; unreadable file; foreign file not overwritten; old schema refused with refresh disabled and rebuilt with it; stale detection on added, edited and removed files; lookup tiers, kind filter, ambiguity candidates, near-miss list. Prior art to migrate: `test_cli_and_auto_refresh`, `test_old_graph_format_is_not_overwritten`, `test_old_schema_is_rebuilt`, `test_resolve_names`. The CLI keeps a thin test that each failure reason prints today's exact message.
- **Golden snapshot (new):** build the fixture project and a frozen, checked-in copy of the pre-refactor package source as test data, then compare graph.json (excluding `meta`) to golden files captured at the commit before the first refactor ticket. Refactor tickets 03–06 must leave it identical. The only sanctioned regeneration is 04's collision-label fix, which the collision case shows; the frozen source contains no collision, so its golden should not move at all.
- Query output (`explain`, `tree`, `affected`, `path`, `outline`, `search`) is checked by exact text against the fixture project, upgrading today's substring checks in `test_queries_render`, before 02 and 03 change the query module.
- Run with `pytest` (or `uv run --no-project --with pytest python -m pytest`). Per AGENTS.md, every new resolution behaviour gets a case in the main test file.

## Out of Scope

- Any change to graph.json's format or the schema version.
- New CLI commands, flags, or changes to any printed text.
- Changing the resolver's budget semantics or what resolves (beyond keeping it identical).
- Performance work.
- Linting, type-checking, CI or pre-commit setup (left for `/retro`).
- Upstream graphify compatibility beyond today's refuse-to-overwrite rule.
- Any third-party dependency.

## Further Notes

- This spec was synthesised straight from the architecture review, without a grilling round. The interface shapes above (exception types vs one type with a reason, callback vs flag for the rebuild notice, constants vs str-enum, where near-miss scoring lives) are defaults; an implementer may choose the other option named, but not a third without updating this spec.
- If candidate 06 cannot keep lookup-order independence under any design better than "per-depth memo behind private helpers", that default still lands; record the reasoning as an ADR in `docs/adr/` so future reviews don't re-suggest removing the per-depth memo.
- Domain terms introduced here (graph file, name lookup, relation vocabulary, binding, ref) go into `GLOSSARY.md` lazily via `/domain-modeling` when the tickets that name them land.
- The setup commit (`AGENTS.md` "Agent skills" block, `docs/agents/`) should land on master before the integration branch is cut.
