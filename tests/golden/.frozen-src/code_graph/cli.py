"""code-graph command line: build a Python code graph, then query it."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from code_graph import query as Q
from code_graph.graph import SCHEMA, Graph, build, find_graph, stale_files


def _load(args) -> Graph:
    path = Path(args.graph) if args.graph else find_graph(Path.cwd())
    if path is None or not path.is_file():
        sys.exit("code-graph: no code-graph-out/graph.json here or above. Run `code-graph build [DIR]` first.")
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        sys.exit(f"code-graph: cannot read {path}: {exc}")
    meta = data.get("meta") if isinstance(data, dict) else None
    if not (isinstance(meta, dict) and "root" in meta and "schema" in meta):
        # Written by upstream graphify or something else: never overwrite it unasked.
        sys.exit(f"code-graph: {path} was not written by code-graph. "
                 "Run `code-graph build DIR` to replace it, or pass --graph.")
    if args.no_refresh:
        if meta["schema"] != SCHEMA:
            sys.exit(f"code-graph: {path} uses an older graph format. Run `code-graph build DIR` "
                     "or drop --no-refresh.")
    elif meta["schema"] != SCHEMA or stale_files(path, meta):
        print("code-graph: graph is out of date, rebuilding...", file=sys.stderr)
        data = build((path.parent / meta["root"]).resolve(), path.parent)[1]
    return Graph(data)


def _one(g: Graph, name: str, kind: str | None = None) -> str:
    """The single node `name` refers to (of the given kind, if any), or exit listing the candidates."""
    hits = [n for n in g.resolve(name) if kind in (None, g.nodes[n]["kind"])]
    if not hits:
        near = Q.search_scores(g, name)[:8]
        msg = f"code-graph: no {kind or 'node'} named {name!r}."
        if near:
            msg += " Closest:\n" + "\n".join("  " + Q.node_line(g, n) for _, n in near)
        sys.exit(msg)
    if len(hits) > 1:
        sys.exit(f"code-graph: {name!r} is ambiguous ({len(hits)} matches); pass one id:\n"
                 + "\n".join("  " + Q.node_line(g, n) for n in hits[:20]))
    return hits[0]


def _build(args) -> None:
    out, data = build(Path(args.dir), Path(args.out) if args.out else None)
    print(f"{len(data['nodes'])} nodes, {len(data['edges'])} edges from "
          f"{len(data['meta']['files'])} files -> {os.path.relpath(out)}")
    for err in data["errors"][:20]:
        print(f"  skipped {err}", file=sys.stderr)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="code-graph", description=__doc__)
    p.add_argument("--graph", help="path to graph.json (default: nearest code-graph-out/graph.json)")
    p.add_argument("--no-refresh", action="store_true", help="don't rebuild a stale graph")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    b = sub.add_parser("build", aliases=["update"], help="extract DIR into DIR/code-graph-out/graph.json")
    b.add_argument("dir", nargs="?", default=".")
    b.add_argument("--out", help="output directory (default: DIR/code-graph-out)")
    b.set_defaults(run=None)

    s = sub.add_parser("search", help="rank nodes by name/doc match")
    s.add_argument("text")
    s.add_argument("-n", type=int, default=15)
    s.set_defaults(run=lambda g, a: Q.search(g, a.text, a.n))

    e = sub.add_parser("explain", help="a node with all its edges")
    e.add_argument("name")
    e.add_argument("-n", type=int, default=25, help="max entries per edge group")
    e.set_defaults(run=lambda g, a: Q.explain(g, _one(g, a.name), a.n))

    for cmd, direction, text in (("callers", "in", "who calls NAME"), ("callees", "out", "what NAME calls")):
        c = sub.add_parser(cmd, help=text)
        c.add_argument("name")
        c.add_argument("-d", "--depth", type=int, default=1)
        c.set_defaults(run=lambda g, a, direction=direction: Q.tree(g, _one(g, a.name), direction, depth=a.depth))

    a = sub.add_parser("affected", help="what may break if NAME changes")
    a.add_argument("name")
    a.add_argument("-d", "--depth", type=int, default=3)
    a.set_defaults(run=lambda g, a: Q.affected(g, _one(g, a.name), a.depth))

    pa = sub.add_parser("path", help="shortest path between two nodes")
    pa.add_argument("src")
    pa.add_argument("dst")
    pa.add_argument("--directed", action="store_true", help="follow edge direction only")
    pa.set_defaults(run=lambda g, a: Q.path(g, _one(g, a.src), _one(g, a.dst), a.directed))

    o = sub.add_parser("outline", help="definitions in a file, with signatures and lines")
    o.add_argument("file")
    o.set_defaults(run=lambda g, a: Q.outline(g, _one(g, a.file, "module")))

    args = p.parse_args(argv)
    if args.run is None:
        _build(args)
    else:
        print(args.run(_load(args), args))


if __name__ == "__main__":
    main()
