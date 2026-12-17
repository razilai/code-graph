"""The graph's vocabulary: relation names, node kinds and the external-id prefix.

These are the exact strings written to graph.json, so they are plain `str` constants
(not an enum) and must not change without bumping the graph schema.
"""
from __future__ import annotations


class Rel:
    """Edge relations."""
    CONTAINS = "contains"          # module/class/function -> a definition nested in it
    CALLS = "calls"
    REFERENCES = "references"      # used without being called (callbacks, isinstance, ...)
    IMPORTS = "imports"
    INHERITS = "inherits"
    OVERRIDES = "overrides"
    DECORATED_BY = "decorated_by"


class Kind:
    """Node kinds."""
    MODULE = "module"
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"
    EXTERNAL = "external"          # a module outside the project, id is EXTERNAL_PREFIX + top-level name


def _values(names: type) -> tuple[str, ...]:
    """A vocabulary class's constants, in definition order."""
    return tuple(v for k, v in vars(names).items() if k.isupper())


RELATIONS = _values(Rel)
KINDS = _values(Kind)

EXTERNAL_PREFIX = "ext:"
