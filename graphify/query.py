"""Graph queries. Each returns plain text sized for an agent's context window."""
from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Iterable

from graphify.graph import IN, OUT, Direction, Graph
from graphify.lookup import near_misses
from graphify.vocabulary import RELATIONS, Kind, Rel

# relation -> (label for outgoing edges, label for incoming edges), in display order
REL_LABELS = {
    Rel.CONTAINS: ("contains", "defined in"),
    Rel.INHERITS: ("inherits", "subclassed by"),
    Rel.OVERRIDES: ("overrides", "overridden by"),
    Rel.DECORATED_BY: ("decorated by", "decorates"),
    Rel.CALLS: ("calls", "called by"),
    Rel.REFERENCES: ("references", "referenced by"),
    Rel.IMPORTS: ("imports", "imported by"),
}


def _where(n: dict) -> str:
    if not n.get("file"):
        return ""
    if n["kind"] == Kind.MODULE:
        return n["file"]
    end = n.get("end_line")
    return f"{n['file']}:{n['line']}" + (f"-{end}" if end and end != n["line"] else "")


def node_line(g: Graph, nid: str) -> str:
    n = g.nodes.get(nid, {"kind": "?", "id": nid})
    where = _where(n)
    return f"[{n['kind']}] {nid}" + (f"  {where}" if where else "")


# --------------------------------------------------------------------------- search


def search(g: Graph, text: str, limit: int = 15) -> str:
    hits = near_misses(g, text)[:limit]
    if not hits:
        return f"No nodes match {text!r}."
    lines = []
    for nid in hits:
        n = g.nodes[nid]
        extra = n.get("signature") if n["kind"] in (Kind.FUNCTION, Kind.METHOD) else n.get("doc")
        lines.append(node_line(g, nid) + (f"\n    {extra}" if extra else ""))
    return "\n".join(lines)


# --------------------------------------------------------------------------- explain


def _grouped(g: Graph, nid: str, limit: int) -> list[str]:
    out = []
    for rel, labels in REL_LABELS.items():
        for direction, label in zip((OUT, IN), labels):
            es = g.edges(nid, direction, (rel,))
            if not es:
                continue
            if rel == Rel.CONTAINS and direction == OUT:
                es.sort(key=lambda oe: g.nodes.get(oe[0], {}).get("line", 0))
            else:
                es.sort(key=lambda oe: oe[0])
            out.append(f"  {label} ({len(es)}):")
            for other, e in es[:limit]:
                at = ""
                if rel not in (Rel.CONTAINS, Rel.INHERITS) and not g.is_external(e["source"]):
                    at = f"  @{g.nodes[e['source']]['file']}:{e['line']}"
                    if e.get("count", 1) > 1:
                        at += f" (x{e['count']})"
                out.append(f"    {node_line(g, other)}{at}")
            if len(es) > limit:
                out.append(f"    ... +{len(es) - limit} more")
    return out


def explain(g: Graph, nid: str, limit: int = 25) -> str:
    n = g.nodes[nid]
    lines = [node_line(g, nid)]
    if n.get("signature"):
        lines.append(f"  {n['signature']}")
    if n.get("doc"):
        lines.append(f"  \"{n['doc']}\"")
    lines += _grouped(g, nid, limit) or ["  (no edges)"]
    return "\n".join(lines)


# --------------------------------------------------------------------------- traversal

CALL_RELS = (Rel.CALLS, Rel.REFERENCES)
LINK_RELS = tuple(r for r in RELATIONS if r != Rel.CONTAINS)          # what `path` may follow
DEPENDENT_RELS = tuple(r for r in LINK_RELS if r != Rel.OVERRIDES)    # incoming: a dependent of the target


def tree(g: Graph, nid: str, direction: Direction, rels: tuple[str, ...] = CALL_RELS, depth: int = 1,
         limit: int = 200) -> str:
    """Indented call tree. direction OUT = callees, IN = callers."""
    lines = [node_line(g, nid)]
    seen = {nid}

    def walk(cur: str, d: int, indent: str) -> None:
        others = sorted(dict(g.edges(cur, direction, rels)).items())
        for other, e in others:
            if len(lines) >= limit:
                return
            tag = "" if e["relation"] == Rel.CALLS else f" ({e['relation']})"
            if other in seen:
                lines.append(f"{indent}{other}{tag}  (seen)")
                continue
            seen.add(other)
            lines.append(f"{indent}{node_line(g, other)}{tag}")
            if d < depth:
                walk(other, d + 1, indent + "  ")

    walk(nid, 1, "  ")
    if len(lines) == 1:
        lines.append("  (none)")
    elif len(lines) >= limit:
        lines.append(f"  ... truncated at {limit} lines")
    return "\n".join(lines)


def _bfs(start: str, neighbours: Callable[[str], Iterable[tuple[str, dict, str]]], depth: float = math.inf,
         goal: str | None = None) -> dict[str, tuple[int, str, dict, str]]:
    """Breadth-first walk from start: {node: (distance, parent, edge, arrow)}."""
    found: dict[str, tuple[int, str, dict, str]] = {start: (0, "", {}, "")}
    q = deque([start])
    while q and goal not in found:
        cur = q.popleft()
        if found[cur][0] >= depth:
            continue
        for other, e, arrow in neighbours(cur):
            if other not in found:
                found[other] = (found[cur][0] + 1, cur, e, arrow)
                q.append(other)
    return found


def affected(g: Graph, nid: str, depth: int = 3, limit: int = 300) -> str:
    """Everything that may break if nid changes: transitive callers, importers,
    subclasses, and callers of the base method nid overrides."""
    def dependents(cur: str) -> list[tuple[str, dict, str]]:
        if cur != nid and g.nodes[cur]["kind"] == Kind.MODULE:   # a module importing X isn't a call path
            return []
        return ([(src, e, e["relation"]) for src, e in g.edges(cur, IN, DEPENDENT_RELS)]
                + [(base, e, "overridden") for base, e in g.edges(cur, OUT, (Rel.OVERRIDES,))])

    hits = sorted((d, n, via) for n, (d, _, _, via) in _bfs(nid, dependents, depth).items() if n != nid)
    if not hits:
        return node_line(g, nid) + "\n  nothing depends on it in the graph."
    files = sorted({g.nodes[n]["file"] for _, n, _ in hits if not g.is_external(n)})
    lines = [node_line(g, nid), f"  {len(hits)} dependents in {len(files)} files (depth <= {depth})"]
    lines += [f"  {d} {via:<12} {node_line(g, n)}" for d, n, via in hits[:limit]]
    if len(hits) > limit:
        lines.append(f"  ... +{len(hits) - limit} more")
    return "\n".join(lines + ["files: " + ", ".join(files)])


def path(g: Graph, src: str, dst: str, directed: bool = False) -> str:
    """Shortest chain of non-`contains` edges from src to dst."""
    def steps(cur: str) -> list[tuple[str, dict, str]]:
        out = [(dst, e, "->") for dst, e in g.edges(cur, OUT, LINK_RELS)]
        if not directed:
            out += [(src, e, "<-") for src, e in g.edges(cur, IN, LINK_RELS)]
        return out

    found = _bfs(src, steps, goal=dst)
    if dst not in found:
        return f"No path from {src} to {dst}."
    lines, cur = [node_line(g, dst)], dst
    while cur != src:
        _, cur, e, arrow = found[cur]
        rel = e["relation"]
        lines += [f"  --{rel}-->" if arrow == "->" else f"  <--{rel}--", node_line(g, cur)]
    return f"{found[dst][0]} hops\n" + "\n".join(reversed(lines))


# --------------------------------------------------------------------------- files


def outline(g: Graph, module_id: str) -> str:
    mod = g.nodes[module_id]
    lines = [node_line(g, module_id)]
    if mod.get("doc"):
        lines.append(f"  \"{mod['doc']}\"")
    imports = sorted(dst for dst, _ in g.edges(module_id, OUT, (Rel.IMPORTS,)))
    if imports:
        lines.append("  imports: " + ", ".join(imports))
    for n, depth in g.members(module_id):
        d = g.nodes[n]
        indent = "  " * depth
        head = d.get("signature") or f"{d['kind']} {d['label']}"
        lines.append(f"{indent}{d['line']:>5}  {head}" + (f"  # {d['doc']}" if d.get("doc") else ""))
    return "\n".join(lines)
