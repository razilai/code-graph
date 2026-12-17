# 01: Safety net: golden snapshot and pinned output

Spec: `.scratch/deepen-modules/spec.md` (Testing Decisions).

**What to build:** a test suite that fails loudly if any later refactor changes what code-graph produces. Build graph.json for the existing fixture project and for a frozen, checked-in copy of the current package source, and compare each (excluding `meta`) to golden files captured now. Upgrade the query-output checks from substrings to exact text for every command. Pin today's resolver budget and file-order behaviour. No production code changes in this ticket.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] A frozen copy of the current package source is checked in as test data (not importable as a package, not collected by pytest).
- [x] Golden graph.json files (meta excluded, stable ordering) exist for the fixture project and the frozen source, and a test compares fresh builds against them.
- [x] Regenerating goldens is a deliberate, documented step, not something a normal test run does.
- [x] `search`, `explain`, `callers`, `callees`, `affected`, `path` (directed and undirected), and `outline` are each checked by exact text against the fixture project.
- [x] An alias chain just inside the recursion budget resolves, and one just past it does not; both are pinned by tests.
- [x] The file-order independence test also asserts the importer's own edge, not only the target's.
- [x] Full suite green; no file under the package changed.

## Comments

- 2026-12-16: Resolved on integration branch `deepen-modules`, merge d171b99 (work d80036b). Code-review fixes merged in b5f5ea1.
