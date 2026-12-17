"""Build, store and open the code graph (code-graph-out/graph.json)."""
from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from collections.abc import Callable, Collection
from enum import Enum
from pathlib import Path

from code_graph.extract import collect_files, extract
from code_graph.vocabulary import Kind, Rel

GRAPH_DIR = "code-graph-out"
GRAPH_FILE = "graph.json"
SCHEMA = 1


class Direction(str, Enum):
    """Which of a node's edges to follow."""
    OUT = "out"   # from the node
    IN = "in"     # into the node


OUT = Direction.OUT
IN = Direction.IN


def build(root: Path, graph_file: Path | None = None) -> tuple[Path, dict]:
    """Extract root and write it to graph_file (default root/code-graph-out/graph.json)."""
    root = root.resolve()
    path = (graph_file or root / GRAPH_DIR / GRAPH_FILE).resolve()
    files = collect_files(root)
    data = extract(root, files)
    data["meta"] = {
        "schema": SCHEMA,
        "root": os.path.relpath(root, path.parent),
        "files": _fingerprint(root, files),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")))
    tmp.replace(path)
    return path, data


def _fingerprint(root: Path, files: list[Path]) -> dict[str, int]:
    out = {}
    for f in files:
        try:
            out[f.relative_to(root).as_posix()] = f.stat().st_mtime_ns
        except OSError:
            pass
    return out


def find_graph(start: Path) -> Path | None:
    """Nearest code-graph-out/graph.json at or above start."""
    start = start.resolve()
    for d in (start, *start.parents):
        p = d / GRAPH_DIR / GRAPH_FILE
        if p.is_file():
            return p
    return None


class OpenError(Exception):
    """A graph could not be opened. `path` is the graph file concerned (None if none was found)."""

    def __init__(self, path: Path | None):
        super().__init__(str(path))
        self.path = path


class NoGraph(OpenError):
    """No graph file was given and none was found, or the given file does not exist."""


class Unreadable(OpenError):
    """The graph file could not be read or is not valid JSON; `detail` says why."""

    def __init__(self, path: Path, detail: str):
        super().__init__(path)
        self.detail = detail

    def __str__(self) -> str:
        return f"{self.path}: {self.detail}"


class ForeignGraph(OpenError):
    """The file has no code-graph meta block (e.g. written by upstream graphify); never overwritten."""


class OldSchema(OpenError):
    """The graph uses an older format and refresh is disabled, so it cannot be rebuilt."""


def _project_root(graph_file: Path, meta: dict) -> Path:
    """The directory a graph was extracted from, as recorded in its meta block."""
    return (graph_file.parent / meta["root"]).resolve()


def _stale_files(graph_file: Path, meta: dict) -> list[str]:
    """Files added, removed or modified since the graph was built."""
    root = _project_root(graph_file, meta)
    now = _fingerprint(root, collect_files(root))
    old = meta.get("files", {})
    return sorted(k for k in now.keys() | old.keys() if now.get(k) != old.get(k))


def open_graph(graph_file: Path | None = None, *, refresh: bool = True,
               on_rebuild: Callable[[Path], None] | None = None) -> Graph:
    """Open graph_file (default: nearest code-graph-out/graph.json at or above the cwd), fresh.

    A stale graph (files added, removed or edited, or an older schema) is rebuilt into
    the same file when refresh is allowed; on_rebuild is told the path first.
    """
    path = Path(graph_file) if graph_file else find_graph(Path.cwd())
    if path is None or not path.is_file():
        raise NoGraph(path)
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise Unreadable(path, str(exc)) from exc
    meta = data.get("meta") if isinstance(data, dict) else None
    if not (isinstance(meta, dict) and "root" in meta and "schema" in meta):
        raise ForeignGraph(path)
    if not refresh:
        if meta["schema"] != SCHEMA:
            raise OldSchema(path)
    elif meta["schema"] != SCHEMA or _stale_files(path, meta):
        if on_rebuild:
            on_rebuild(path)
        data = build(_project_root(path, meta), path)[1]
    return Graph(data)


class Graph:
    """Read-only view over graph.json that answers questions about nodes and their edges.

    Node and edge records are graph.json's plain dicts.
    """

    def __init__(self, data: dict):
        self.meta = data.get("meta", {})
        self.nodes: dict[str, dict] = {n["id"]: n for n in data["nodes"]}
        self._out: dict[str, list[dict]] = defaultdict(list)
        self._in: dict[str, list[dict]] = defaultdict(list)
        self.degree: Counter[str] = Counter()   # edges other than `contains`
        for e in data.get("edges", []):
            self._out[e["source"]].append(e)
            self._in[e["target"]].append(e)
            if e["relation"] != Rel.CONTAINS:
                self.degree.update((e["source"], e["target"]))

    def edges(self, nid: str, direction: Direction | str, rels: Collection[str] | None = None) -> list[tuple[str, dict]]:
        """(other end, edge) for nid's edges in direction OUT or IN, of the given relations
        (default all), in graph.json order. Any other direction raises ValueError."""
        edges, end = (self._out, "target") if Direction(direction) is OUT else (self._in, "source")
        return [(e[end], e) for e in edges.get(nid, ()) if rels is None or e["relation"] in rels]

    def members(self, module_id: str) -> list[tuple[str, int]]:
        """(id, nesting depth) of every definition in a module, in source order; depth 1 is top level."""
        found, todo = [], [(module_id, 0)]
        while todo:
            cur, depth = todo.pop()
            for child, _ in self.edges(cur, OUT, (Rel.CONTAINS,)):
                found.append((child, depth + 1))
                todo.append((child, depth + 1))
        return sorted(found, key=lambda m: self.nodes[m[0]]["line"])

    def is_external(self, nid: str) -> bool:
        """Whether nid is a module outside the project (no file, no definitions, no outgoing edges)."""
        return self.nodes.get(nid, {}).get("kind") == Kind.EXTERNAL
