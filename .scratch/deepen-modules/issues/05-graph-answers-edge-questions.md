# 05: Graph answers edge questions

Spec: `.scratch/deepen-modules/spec.md` (candidate 03, Graph part).

**What to build:** the Graph answers the questions queries keep re-deriving: a node's edges filtered by relations and direction, the members of a module, whether a node is external. Queries (`explain`, call trees, `affected`, `path`, `outline`) use these instead of reading adjacency dicts and comparing relation strings, and `outline` no longer encodes id dot-depth or file matching itself. Node and edge records stay plain dicts; display concerns stay in the query module.

**Blocked by:** 02 (Relation vocabulary), 04 (One name lookup)

**Status:** resolved

- [x] Graph exposes a small question set covering edges by relation and direction, module members, and externality.
- [x] No query filters raw edge lists by relation string or reads the adjacency dicts directly.
- [x] Graph-seam tests cover each question on the fixture project.
- [x] Exact-text query tests unchanged and green.
- [x] Golden snapshot unchanged.

## Comments

- 2026-12-16: Resolved on integration branch `deepen-modules`, merge c887692 (work b096edc). Code-review fixes merged in b5f5ea1.
