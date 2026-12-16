# 06: Bindings and refs as named types

Spec: `.scratch/deepen-modules/spec.md` (candidate 05).

**What to build:** inside extraction, binding entries (def, self, import, value, ann, unknown, none) and resolver refs (symbol, instance, super, namespace, external) become small immutable, hashable named types. The checks the resolver repeats ("is a def", "the class this ref names", "a code target, i.e. a non-module symbol", "self's class") are answered once each, on or beside those types, and every positional index chain is gone. Nothing outside extraction changes.

**Blocked by:** 02 (Relation vocabulary)

**Status:** ready-for-agent

- [ ] Named, immutable, hashable types for bindings and refs; usable in sets and memo keys as tuples are today.
- [ ] Each recurring check has exactly one implementation; the three divergent "symbol of kind X" copies are gone.
- [ ] No tag-string comparison or positional index into a binding or ref remains in the resolver or driver.
- [ ] Golden snapshot unchanged; every existing resolution test green.
