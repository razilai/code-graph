# 03: Open a fresh graph

Spec: `.scratch/deepen-modules/spec.md` (candidate 01).

**What to build:** the graph module owns opening a graph. One interface takes an optional explicit graph file and whether refresh is allowed, and returns a ready Graph or fails with a distinct reason: no graph found, unreadable, foreign (not written by graphify-lite), old schema with refresh disabled. When a stale graph is refreshed, it is rebuilt into the file that was opened, so `--graph path/to/custom.json` stops rebuilding on every run. The CLI keeps only argument parsing and printing today's messages, including the stderr "rebuilding" notice, which the graph module reports but never prints.

**Blocked by:** 01 (Safety net)

**Status:** ready-for-agent

- [ ] One open interface in the graph module; the CLI no longer parses graph.json, validates meta, or decides on rebuilds.
- [ ] The project root of a graph is derived from its meta in exactly one place.
- [ ] Building can target a specific graph file; `graphify build --out DIR` still writes `DIR/graph.json`.
- [ ] Regression test: a stale custom-named graph file is rebuilt in place, and the next run does not rebuild.
- [ ] Graph-module tests (no `main()`) cover: no graph found, unreadable file, foreign file left untouched, old schema refused with refresh disabled and rebuilt with it, stale detection for added, edited and removed files.
- [ ] Existing CLI-level tests for refresh, foreign graphs and old schemas are migrated to the graph-module seam; a thin CLI test checks each failure reason still prints today's exact message.
- [ ] The shallow load helper is folded into open or removed.
- [ ] Golden snapshot and exact-text query tests unchanged.
