# 04: One name lookup

Spec: `.scratch/deepen-modules/spec.md` (candidate 02).

**What to build:** one interface turns a user-supplied name plus an optional node kind into exactly one node id, or fails with "not found" (carrying up to 8 closest ids) or "ambiguous" (carrying the ranked candidates). Resolution tiers and ranking stay as they are today. Near-miss scoring lives with lookup and the `search` command reuses it, so the CLI stops reaching into queries to build error messages. Every command resolves names through this one interface, and query functions only ever receive ids it produced.

**Blocked by:** 02 (Relation vocabulary), 03 (Open a fresh graph)

**Status:** resolved

- [x] One lookup interface; the CLI's own resolution helper is reduced to printing the failure.
- [x] Every README name form (full id, dotted suffix, bare name, `path/to/file.py`, `file.py:name`) resolves as before.
- [x] Tests at the lookup seam cover: each tier, tier precedence, ranking ties, kind filter (module-only for outline), ambiguity candidates, near-miss list for a typo, no match at all.
- [x] `search` output unchanged (exact-text test green).
- [x] CLI ambiguity and no-match messages unchanged, checked by a thin CLI test.
- [x] Golden snapshot unchanged.

## Comments

- 2026-12-16: Resolved on integration branch `deepen-modules`, merge a868635 (work 03a997a). Code-review fixes merged in b5f5ea1.
