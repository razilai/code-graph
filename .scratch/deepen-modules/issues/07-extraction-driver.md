# 07: Extraction driver: index → parse → emit edges

Spec: `.scratch/deepen-modules/spec.md` (candidate 04).

**What to build:** extraction reads as three steps: build the module index from the file list, parse each file into scopes, emit edges. The module index registers its own suffix and canonical names. Each edge relation is produced by its own rule, and "a call edge supersedes a reference edge between the same pair" is an explicit rule that holds whatever order the rules run in. When two files map to one module id, the path-based fallback id stays, but the module's label becomes its real last name part instead of `py`.

**Blocked by:** 06 (Bindings and refs as named types)

**Status:** resolved

- [x] The extraction entry point reads as index → parse → emit edges; no edge rule is inline in it.
- [x] The module index owns its own name registration.
- [x] The calls-supersede-references rule is explicit; a test shows a pair that is both called and referenced gets only a call edge.
- [x] New resolution test: two files mapping to one module id produce the fallback id with a meaningful label.
- [x] Golden snapshot unchanged for the frozen source (it has no collision); the fixture project's golden changes only if the new collision case lives in it, and that change is reviewed and regenerated deliberately.
- [x] Full suite green.

## Comments

- 2026-12-16: Resolved on integration branch `deepen-modules`, merge 1f1514f (work cbdffeb). Code-review fixes merged in b5f5ea1.
