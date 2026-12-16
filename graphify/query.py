"""Graph queries. Each returns plain text sized for an agent's context window."""
from __future__ import annotations

import math
import re
from collections import deque
from collections.abc import Callable, Iterable

from graphify.graph import Graph
from graphify.vocabulary import Kind, Rel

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

_STOP = set("""a an and are as at be by can do does for from how i in is it of on or the
this to what when where which who why with use used uses using code function method class""".split())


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


def _ident_tokens(text: str) -> list[str]:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [t for t in re.split(r"[^A-Za-z0-9]+", text.lower()) if t]


def _terms(text: str) -> list[str]:
    return [t for t in _ident_tokens(text) if len(t) > 1 and t not in _STOP]


# --------------------------------------------------------------------------- search


def search_scores(g: Graph, text: str) -> list[tuple[float, str]]:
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
            if n["kind"] == Kind.EXTERNAL:
                s *= 0.5
            scored.append((s * (1 + 0.15 * math.log1p(g.degree[nid])), nid))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return scored


def search(g: Graph, text: str, limit: int = 15) -> str:
    hits = search_scores(g, text)[:limit]
    if not hits:
        return f"No nodes match {text!r}."
    lines = []
    for _, nid in hits:
        n = g.nodes[nid]
        extra = n.get("signature") if n["kind"] in (Kind.FUNCTION, Kind.METHOD) else n.get("doc")
        lines.append(node_line(g, nid) + (f"\n    {extra}" if extra else ""))
    return "\n".join(lines)


# --------------------------------------------------------------------------- explain


def _grouped(g: Graph, nid: str, limit: int) -> list[str]:
    out = []
    for rel, labels in REL_LABELS.items():
        for direction, edges in (("out", g.out[nid]), ("in", g.inn[nid])):
            es = [e for e in edges if e["relation"] == rel]
            if not es:
                continue
            label = labels[0 if direction == "out" else 1]
            other = "target" if direction == "out" else "source"
            if rel == Rel.CONTAINS and direction == "out":
                es.sort(key=lambda e: g.nodes.get(e[other], {}).get("line", 0))
            else:
                es.sort(key=lambda e: e[other])
            out.append(f"  {label} ({len(es)}):")
            for e in es[:limit]:
                at = ""
                if rel not in (Rel.CONTAINS, Rel.INHERITS) and g.nodes[e["source"]].get("file"):
                    at = f"  @{g.nodes[e['source']]['file']}:{e['line']}"
                    if e.get("count", 1) > 1:
                        at += f" (x{e['count']})"
                out.append(f"    {node_line(g, e[other])}{at}")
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


def tree(g: Graph, nid: str, direction: str, rels: tuple[str, ...] = CALL_RELS, depth: int = 1,
         limit: int = 200) -> str:
    """Indented call tree. direction 'out' = callees, 'in' = callers."""
    lines = [node_line(g, nid)]
    seen = {nid}

    def walk(cur: str, d: int, indent: str) -> None:
        edges = g.out[cur] if direction == "out" else g.inn[cur]
        others = sorted({e["target" if direction == "out" else "source"]: e for e in edges
                         if e["relation"] in rels}.items())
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
        return ([(e["source"], e, e["relation"]) for e in g.inn[cur] if e["relation"] not in (Rel.CONTAINS, Rel.OVERRIDES)]
                + [(e["target"], e, "overridden") for e in g.out[cur] if e["relation"] == Rel.OVERRIDES])

    hits = sorted((d, n, via) for n, (d, _, _, via) in _bfs(nid, dependents, depth).items() if n != nid)
    if not hits:
        return node_line(g, nid) + "\n  nothing depends on it in the graph."
    files = sorted({g.nodes[n]["file"] for _, n, _ in hits if g.nodes[n].get("file")})
    lines = [node_line(g, nid), f"  {len(hits)} dependents in {len(files)} files (depth <= {depth})"]
    lines += [f"  {d} {via:<12} {node_line(g, n)}" for d, n, via in hits[:limit]]
    if len(hits) > limit:
        lines.append(f"  ... +{len(hits) - limit} more")
    return "\n".join(lines + ["files: " + ", ".join(files)])


def path(g: Graph, src: str, dst: str, directed: bool = False) -> str:
    """Shortest chain of non-`contains` edges from src to dst."""
    def steps(cur: str) -> list[tuple[str, dict, str]]:
        out = [(e["target"], e, "->") for e in g.out[cur]]
        if not directed:
            out += [(e["source"], e, "<-") for e in g.inn[cur]]
        return [s for s in out if s[1]["relation"] != Rel.CONTAINS]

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
    members = [n for n, d in g.nodes.items() if d.get("file") == mod["file"] and n != module_id]
    members.sort(key=lambda n: g.nodes[n]["line"])
    lines = [node_line(g, module_id)]
    if mod.get("doc"):
        lines.append(f"  \"{mod['doc']}\"")
    imports = sorted(e["target"] for e in g.out[module_id] if e["relation"] == Rel.IMPORTS)
    if imports:
        lines.append("  imports: " + ", ".join(imports))
    base_depth = module_id.count(".")
    for n in members:
        d = g.nodes[n]
        indent = "  " * (n.count(".") - base_depth)
        head = d.get("signature") or f"{d['kind']} {d['label']}"
        lines.append(f"{indent}{d['line']:>5}  {head}" + (f"  # {d['doc']}" if d.get("doc") else ""))
    return "\n".join(lines)
