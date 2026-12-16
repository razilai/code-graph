"""Build, store and load the code graph (graphify-out/graph.json)."""
from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from graphify.extract import collect_files, extract
from graphify.vocabulary import EXTERNAL_PREFIX, Kind, Rel

GRAPH_DIR = "graphify-out"
GRAPH_FILE = "graph.json"
SCHEMA = 1


def build(root: Path, out_dir: Path | None = None) -> tuple[Path, dict]:
    """Extract root and write <out_dir or root/graphify-out>/graph.json."""
    root = root.resolve()
    out_dir = (out_dir or root / GRAPH_DIR).resolve()
    files = collect_files(root)
    data = extract(root, files)
    data["meta"] = {
        "schema": SCHEMA,
        "root": os.path.relpath(root, out_dir),
        "files": _fingerprint(root, files),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / GRAPH_FILE
    tmp = path.with_suffix(".tmp")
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


def stale_files(graph_path: Path, meta: dict) -> list[str]:
    """Files added, removed or modified since the graph was built."""
    root = (graph_path.parent / meta["root"]).resolve()
    now = _fingerprint(root, collect_files(root))
    old = meta.get("files", {})
    return sorted(k for k in now.keys() | old.keys() if now.get(k) != old.get(k))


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

    @classmethod
    def load(cls, path: Path) -> "Graph":
        return cls(json.loads(Path(path).read_text()))

    def resolve(self, name: str) -> list[str]:
        """Node ids matching a user-supplied name, best tier only.

        Accepts an exact id, a dotted suffix (`Graph.load`), a bare name,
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
