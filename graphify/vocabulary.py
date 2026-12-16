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


RELATIONS = (Rel.CONTAINS, Rel.CALLS, Rel.REFERENCES, Rel.IMPORTS, Rel.INHERITS, Rel.OVERRIDES,
             Rel.DECORATED_BY)
KINDS = (Kind.MODULE, Kind.CLASS, Kind.FUNCTION, Kind.METHOD, Kind.EXTERNAL)

EXTERNAL_PREFIX = "ext:"
