# 02: Relation vocabulary defined once

Spec: `.scratch/deepen-modules/spec.md` (candidate 03, vocabulary part).

**What to build:** relation names (`contains`, `calls`, `references`, `imports`, `inherits`, `overrides`, `decorated_by`), node kinds (`module`, `class`, `function`, `method`, `external`) and the external-id prefix are defined in exactly one place. Extraction, the Graph, queries and tests all use that definition instead of bare strings. This is the prefactor that lets the graph lane and the extract lane proceed without editing the same strings.

**Blocked by:** 01 (Safety net)

**Status:** resolved

- [x] One definition of relations, node kinds and the external prefix; stdlib only, Python 3.10-compatible (no `StrEnum`).
- [x] No bare relation, node-kind or external-prefix string literal remains in extraction, graph or query code outside that definition.
- [x] Tests reference the shared definition where they name relations or kinds.
- [x] graph.json serialises identically: golden snapshot unchanged, schema version unchanged.
- [x] Exact-text query tests unchanged and green.

## Comments

- 2026-12-16: Resolved on integration branch `deepen-modules`, merge acd2c8b (work 90e4cb7). Code-review fixes merged in b5f5ea1.
