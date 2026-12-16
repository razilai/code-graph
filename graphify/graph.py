"""Build, store and open the code graph (graphify-out/graph.json)."""
from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable

from graphify.extract import collect_files, extract
from graphify.vocabulary import EXTERNAL_PREFIX, Kind, Rel

GRAPH_DIR = "graphify-out"
GRAPH_FILE = "graph.json"
SCHEMA = 1


def build(root: Path, out_dir: Path | None = None, *, graph_file: Path | None = None) -> tuple[Path, dict]:
    """Extract root and write it to graph_file, else <out_dir or root/graphify-out>/graph.json."""
    root = root.resolve()
    path = (graph_file or (out_dir or root / GRAPH_DIR) / GRAPH_FILE).resolve()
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
    """Nearest graphify-out/graph.json at or above start."""
    start = start.resolve()
    for d in (start, *start.parents):
        p = d / GRAPH_DIR / GRAPH_FILE
        if p.is_file():
            return p
    return None


class OpenError(Exception):
    """A graph could not be opened. `path` is the graph file concerned (None if none was found)."""

    def __init__(self, path: Path | None, detail: str = ""):
        super().__init__(f"{path}: {detail}" if detail else str(path))
        self.path = path
        self.detail = detail


class NoGraph(OpenError):
    """No graph file was given and none was found, or the given file does not exist."""


class Unreadable(OpenError):
    """The graph file could not be read or is not valid JSON; `detail` says why."""


class ForeignGraph(OpenError):
    """The file has no graphify-lite meta block (e.g. written by upstream graphify); never overwritten."""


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
               on_rebuild: Callable[[Path], None] | None = None) -> "Graph":
    """Open graph_file (default: nearest graphify-out/graph.json at or above the cwd), fresh.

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
        data = build(_project_root(path, meta), graph_file=path)[1]
    return Graph(data)


class Graph:
    """Read-only view over graph.json with adjacency indexes."""

    def __init__(self, data: dict):
        self.meta = data.get("meta", {})
        self.nodes: dict[str, dict] = {n["id"]: n for n in data["nodes"]}
        self.out: dict[str, list[dict]] = defaultdict(list)
        self.inn: dict[str, list[dict]] = defaultdict(list)
        self.degree: Counter[str] = Counter()   # edges other than `contains`
        for e in data.get("edges", []):
            self.out[e["source"]].append(e)
            self.inn[e["target"]].append(e)
            if e["relation"] != Rel.CONTAINS:
                self.degree.update((e["source"], e["target"]))

    def resolve(self, name: str) -> list[str]:
        """Node ids matching a user-supplied name, best tier only.

        Accepts an exact id, a dotted suffix (`Graph.resolve`), a bare name,
        `path/to/file.py` (the module) or `file.py:name`.
        """
        name = name.strip()
        if name in self.nodes:
            return [name]
        if ":" in name and not name.startswith(EXTERNAL_PREFIX):
            path, sym = name.rsplit(":", 1)
            in_file = [n for n in self._file_nodes(path) if self.nodes[n]["kind"] != Kind.MODULE]
            return self._rank([n for n in in_file if n.endswith("." + sym) or self.nodes[n]["label"] == sym])
        if name.endswith(".py") or "/" in name:
            mods = [n for n in self._file_nodes(name) if self.nodes[n]["kind"] == Kind.MODULE]
            return self._rank(mods)
        suffix = [n for n in self.nodes if n.endswith("." + name)]
        if suffix:
            return self._rank(suffix)
        low = name.lower()
        return self._rank([n for n, d in self.nodes.items() if d["label"].lower() == low])

    def _file_nodes(self, path: str) -> list[str]:
        path = path.removeprefix("./")
        return [n for n, d in self.nodes.items()
                if d.get("file") and (d["file"] == path or d["file"].endswith("/" + path))]

    def _rank(self, ids: list[str]) -> list[str]:
        return sorted(ids, key=lambda n: (-self.degree[n], n))
