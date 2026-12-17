"""Name lookup: turn a user-supplied name into exactly one node id."""
from __future__ import annotations

import math
import re

from code_graph.graph import Graph
from code_graph.vocabulary import EXTERNAL_PREFIX, Kind


class LookupFailed(Exception):
    """`name` (of node kind `kind`, if given) does not name exactly one node."""

    def __init__(self, name: str, kind: str | None):
        super().__init__(name)
        self.name = name
        self.kind = kind


class NotFound(LookupFailed):
    """No node matches; `closest` holds up to 8 of the closest() ids, best first."""

    def __init__(self, name: str, kind: str | None, closest: list[str]):
        super().__init__(name, kind)
        self.closest = closest


class Ambiguous(LookupFailed):
    """Several nodes match equally well; `candidates` holds all their ids, best first."""

    def __init__(self, name: str, kind: str | None, candidates: list[str]):
        super().__init__(name, kind)
        self.candidates = candidates


def lookup(g: Graph, name: str, kind: str | None = None) -> str:
    """The id of the one node `name` refers to, of the given kind if any.

    Accepts an exact id, `file.py:name`, `path/to/file.py` (the module), a dotted
    suffix (`Graph.out`, or a bare name) or a case-insensitive label; only the first
    of those tiers with any match counts. Raises NotFound or Ambiguous otherwise.
    """
    hits = [n for n in _matches(g, name) if kind in (None, g.nodes[n]["kind"])]
    if not hits:
        raise NotFound(name, kind, closest(g, name)[:8])
    if len(hits) > 1:
        raise Ambiguous(name, kind, hits)
    return hits[0]


def _matches(g: Graph, name: str) -> list[str]:
    """Node ids matching name in its best tier, ranked."""
    name = name.strip()
    if name in g.nodes:
        return [name]
    if ":" in name and not name.startswith(EXTERNAL_PREFIX):
        path, sym = name.rsplit(":", 1)
        in_file = [n for n in _file_nodes(g, path) if g.nodes[n]["kind"] != Kind.MODULE]
        return _rank(g, [n for n in in_file if n.endswith("." + sym) or g.nodes[n]["label"] == sym])
    if name.endswith(".py") or "/" in name:
        return _rank(g, [n for n in _file_nodes(g, name) if g.nodes[n]["kind"] == Kind.MODULE])
    suffix = [n for n in g.nodes if n.endswith("." + name)]
    if suffix:
        return _rank(g, suffix)
    low = name.lower()
    return _rank(g, [n for n, d in g.nodes.items() if d["label"].lower() == low])


def _file_nodes(g: Graph, path: str) -> list[str]:
    path = path.removeprefix("./")
    return [n for n, d in g.nodes.items()
            if d.get("file") and (d["file"] == path or d["file"].endswith("/" + path))]


def _rank(g: Graph, ids: list[str]) -> list[str]:
    """Most-connected first (edges other than `contains`), then by id."""
    return sorted(ids, key=lambda n: (-g.degree[n], n))


# --------------------------------------------------------------------------- closest matches

_STOP = set("""a an and are as at be by can do does for from how i in is it of on or the
this to what when where which who why with use used uses using code function method class""".split())


def _ident_tokens(text: str) -> list[str]:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [t for t in re.split(r"[^A-Za-z0-9]+", text.lower()) if t]


def _terms(text: str) -> list[str]:
    return [t for t in _ident_tokens(text) if len(t) > 1 and t not in _STOP]


def closest(g: Graph, text: str) -> list[str]:
    """Ids of nodes whose name, id, doc or signature match text's words, closest first.

    This is `search`'s ranking, and what NotFound offers instead of a name that matched nothing.
    """
    terms = _terms(text)
    whole = text.strip().lower()
    if not terms and not whole:
        return []
    scored = []
    for nid, n in g.nodes.items():
        label = n["label"].lower()
        ltoks = set(_ident_tokens(n["label"]))
        qn = nid.lower()
        doc = (n.get("doc", "") + " " + n.get("signature", "")).lower()
        s = 0.0
        if label == whole or qn == whole or qn.endswith("." + whole):
            s += 25
        for t in terms:
            if label == t:
                s += 10
            elif t in ltoks:
                s += 5
            elif t in label:
                s += 3
            elif t in qn:
                s += 1.5
            if t in doc:
                s += 1
        if s:
            if g.is_external(nid):
                s *= 0.5
            scored.append((s * (1 + 0.15 * math.log1p(g.degree[nid])), nid))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [nid for _, nid in scored]
