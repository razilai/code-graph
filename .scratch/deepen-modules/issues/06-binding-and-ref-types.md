# 06: Bindings and refs as named types

Spec: `.scratch/deepen-modules/spec.md` (candidate 05).

**What to build:** inside extraction, binding entries (def, self, import, value, ann, unknown, none) and resolver refs (symbol, instance, super, namespace, external) become small immutable, hashable named types. The checks the resolver repeats ("is a def", "the class this ref names", "a code target, i.e. a non-module symbol", "self's class") are answered once each, on or beside those types, and every positional index chain is gone. Nothing outside extraction changes.

**Blocked by:** 02 (Relation vocabulary)

**Status:** resolved

- [x] Named, immutable, hashable types for bindings and refs; usable in sets and memo keys as tuples are today.
- [x] Each recurring check has exactly one implementation; the three divergent "symbol of kind X" copies are gone.
- [x] No tag-string comparison or positional index into a binding or ref remains in the resolver or driver.
- [x] Golden snapshot unchanged; every existing resolution test green.

## Comments

- 2026-12-16: Resolved on integration branch `deepen-modules`, merge 42b2922 (work 2158b51). Code-review fixes merged in b5f5ea1.
