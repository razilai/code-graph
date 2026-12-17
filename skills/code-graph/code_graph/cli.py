"""code-graph command line: build a Python code graph, then query it."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from code_graph import query as Q
from code_graph.graph import GRAPH_FILE, IN, OUT, ForeignGraph, Graph, NoGraph, OldSchema, Unreadable, build, open_graph
from code_graph.lookup import Ambiguous, NotFound, lookup
from code_graph.vocabulary import Kind


def _load(args) -> Graph:
    try:
        return open_graph(args.graph, refresh=not args.no_refresh, on_rebuild=lambda _: print(
            "code-graph: graph is out of date, rebuilding...", file=sys.stderr))
    except NoGraph:
        sys.exit("code-graph: no code-graph-out/graph.json here or above. Run `code-graph build [DIR]` first.")
    except Unreadable as exc:
        sys.exit(f"code-graph: cannot read {exc.path}: {exc.detail}")
    except ForeignGraph as exc:
        # Written by upstream graphify or something else: never overwrite it unasked.
        sys.exit(f"code-graph: {exc.path} was not written by code-graph. "
                 "Run `code-graph build DIR` to replace it, or pass --graph.")
    except OldSchema as exc:
        sys.exit(f"code-graph: {exc.path} uses an older graph format. Run `code-graph build DIR` "
                 "or drop --no-refresh.")


def _one(g: Graph, name: str, kind: str | None = None) -> str:
    """lookup(), exiting with the candidates when it fails."""
    try:
        return lookup(g, name, kind)
    except NotFound as exc:
        msg = f"code-graph: no {exc.kind or 'node'} named {exc.name!r}."
        if exc.closest:
            msg += " Closest:\n" + "\n".join("  " + Q.node_line(g, n) for n in exc.closest)
        sys.exit(msg)
    except Ambiguous as exc:
        sys.exit(f"code-graph: {exc.name!r} is ambiguous ({len(exc.candidates)} matches); pass one id:\n"
                 + "\n".join("  " + Q.node_line(g, n) for n in exc.candidates[:20]))


def _build(args) -> None:
    out, data = build(Path(args.dir), Path(args.out) / GRAPH_FILE if args.out else None)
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

    for cmd, direction, text in (("callers", IN, "who calls NAME"), ("callees", OUT, "what NAME calls")):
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
    o.set_defaults(run=lambda g, a: Q.outline(g, _one(g, a.file, Kind.MODULE)))

    args = p.parse_args(argv)
    if args.run is None:
        _build(args)
    else:
        print(args.run(_load(args), args))


if __name__ == "__main__":
    main()
