import json
import os
import textwrap
from pathlib import Path

import pytest

from code_graph import extract as X
from code_graph import query as Q
from code_graph.cli import main
from code_graph import graph as G
from code_graph import lookup as L
from code_graph.graph import Graph, build
from code_graph.vocabulary import EXTERNAL_PREFIX, KINDS, RELATIONS, Kind, Rel

# Golden graph.json snapshots (meta excluded) for the FILES fixture project and for a frozen copy of
# the package source in tests/golden/.frozen-src (a hidden dir, so neither pytest, the import system
# nor `code-graph build` on this repo picks it up). A normal run only compares. To regenerate after a
# deliberate change in extraction output, run
#     CODE_GRAPH_UPDATE_GOLDEN=1 pytest -k golden
# and review the diff of tests/golden/*.json before committing it.
GOLDEN = Path(__file__).parent / "golden"
FROZEN_SRC = GOLDEN / ".frozen-src"
UPDATE_GOLDEN = os.environ.get("CODE_GRAPH_UPDATE_GOLDEN") == "1"

FILES = {
    "pkg/__init__.py": """
        from .models import User
        from .service import *
    """,
    "pkg/models.py": """
        class Base:
            def save(self):
                self.validate()

            def validate(self):
                pass

        class User(Base):
            def validate(self):
                super().validate()
    """,
    "pkg/db.py": """
        class Database:
            def query(self, sql):
                return sql
    """,
    "pkg/service.py": """
        from typing import Optional
        from .models import User
        from pkg.db import Database
        import pkg.db as dbmod

        class Service:
            def __init__(self, db: Database):
                self.db = db
                self.cache = dbmod.Database()

            def get(self) -> User:
                self.db.query("x")
                return User()

            def run(self):
                u = self.get()
                u.save()
                helper(self.handle)
                self.cache.query("y")

            def handle(self):
                pass

        def helper(cb):
            cb()

        def make() -> "Service":
            return Service(None)

        def main():
            make().run()
            s: Optional[Service] = None
            s.handle()

            def inner():
                return helper(main)

        def shadow():
            helper = lambda: 1
            helper()
            [h() for h in []]
    """,
    "src/nspkg/tool.py": """
        def work():
            pass
    """,
    "pkg/scoping.py": """
        def deco(f):
            return f

        def register(name):
            return deco

        def helper():
            pass

        def wrap(f):
            return f

        @deco
        def decorated():
            pass

        @register("x")
        def registered():
            pass

        def use_global():
            global helper
            helper = wrap(helper)
            helper()

        def outer():
            def cb():
                pass

            def inner():
                nonlocal cb
                cb = wrap(cb)
                cb()

        class Point:
            pass

        def handle(evt):
            match evt:
                case Point(x=helper):
                    helper()
                case Point():
                    pass
                case [*cb]:
                    cb()
                case {"k": 1, **deco}:
                    deco()
                case register:
                    register()
    """,
    "app.py": """
        import json
        import nspkg.tool
        from pkg import User, helper as h

        nspkg.tool.work()
        User().save()
        h(None)
    """,
}


def write(root: Path, files: dict[str, str]) -> None:
    for rel, src in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(src).lstrip())


def make(root: Path, files: dict[str, str]) -> Graph:
    write(root, files)
    return Graph(build(root)[1])


@pytest.fixture(scope="module")
def project(tmp_path_factory) -> tuple[Path, Graph]:
    root = tmp_path_factory.mktemp("proj")
    return root, make(root, FILES)


def has(g: Graph, src: str, rel: str, dst: str) -> bool:
    return any(t == dst for t, _ in g.edges(src, G.OUT, (rel,)))


def _snapshot(data: dict) -> str:
    """graph.json without meta, in a stable order, as diffable text."""
    snap = {k: v for k, v in data.items() if k != "meta"}
    snap["nodes"] = sorted(data["nodes"], key=lambda n: n["id"])
    snap["edges"] = sorted(data["edges"], key=lambda e: json.dumps(e, sort_keys=True))
    return json.dumps(snap, indent=1, sort_keys=True) + "\n"


@pytest.mark.parametrize("name", ["fixture", "frozen-src"])
def test_graph_matches_golden(tmp_path, name):
    if name == "fixture":
        root = tmp_path / "proj"
        write(root, FILES)
    else:
        root = FROZEN_SRC
    _, data = build(root, tmp_path / "out" / "graph.json")
    golden = GOLDEN / f"{name}.json"
    if UPDATE_GOLDEN:
        golden.write_text(_snapshot(data))
        pytest.skip(f"regenerated {golden}")
    assert golden.is_file(), f"missing {golden}; see CODE_GRAPH_UPDATE_GOLDEN at the top of this file"
    assert _snapshot(data) == golden.read_text()


@pytest.mark.parametrize("src,rel,dst", [
    ("pkg.models.Base.save", Rel.CALLS, "pkg.models.Base.validate"),
    ("pkg.models.User", Rel.INHERITS, "pkg.models.Base"),
    ("pkg.models.User.validate", Rel.OVERRIDES, "pkg.models.Base.validate"),
    ("pkg.models.User.validate", Rel.CALLS, "pkg.models.Base.validate"),          # super()
    ("pkg.service.Service.get", Rel.CALLS, "pkg.db.Database.query"),             # self.db via annotated param
    ("pkg.service.Service.get", Rel.CALLS, "pkg.models.User"),
    ("pkg.service.Service.run", Rel.CALLS, "pkg.service.Service.get"),
    ("pkg.service.Service.run", Rel.CALLS, "pkg.models.Base.save"),              # return annotation + MRO
    ("pkg.service.Service.run", Rel.CALLS, "pkg.db.Database.query"),             # self.cache = dbmod.Database()
    ("pkg.service.Service.run", Rel.REFERENCES, "pkg.service.Service.handle"),   # callback
    ("pkg.service.main", Rel.CALLS, "pkg.service.Service.run"),                  # make() -> "Service"
    ("pkg.service.main", Rel.CALLS, "pkg.service.Service.handle"),               # Optional[Service]
    ("pkg.service.main.inner", Rel.REFERENCES, "pkg.service.main"),
    ("pkg.service.main", Rel.CONTAINS, "pkg.service.main.inner"),
    ("app", Rel.CALLS, "src.nspkg.tool.work"),                                   # namespace package
    ("app", Rel.CALLS, "pkg.models.Base.save"),                                  # re-exported class
    ("app", Rel.CALLS, "pkg.service.helper"),                                    # via star import in pkg
    ("app", Rel.IMPORTS, "pkg.models.User"),
    ("app", Rel.IMPORTS, "ext:json"),
    ("pkg.service", Rel.IMPORTS, "pkg.db.Database"),
    ("pkg.scoping.decorated", Rel.DECORATED_BY, "pkg.scoping.deco"),
    ("pkg.scoping.registered", Rel.DECORATED_BY, "pkg.scoping.register"),
    ("pkg.scoping.use_global", Rel.CALLS, "pkg.scoping.helper"),               # global
    ("pkg.scoping.outer.inner", Rel.CALLS, "pkg.scoping.outer.cb"),             # nonlocal
    ("pkg.scoping.handle", Rel.REFERENCES, "pkg.scoping.Point"),                # match class pattern
])
def test_edges(project, src, rel, dst):
    _, g = project
    assert has(g, src, rel, dst), Q.explain(g, src)


@pytest.mark.parametrize("src,rel,dst", [
    ("pkg.scoping.handle", Rel.CALLS, "pkg.scoping.helper"),     # captured by `Point(x=helper)`
    ("pkg.scoping.handle", Rel.CALLS, "pkg.scoping.deco"),       # captured by `**deco`
    ("pkg.scoping.handle", Rel.CALLS, "pkg.scoping.register"),   # captured by `case register`
])
def test_no_edge(project, src, rel, dst):
    _, g = project
    assert not has(g, src, rel, dst), Q.explain(g, src)


def test_graph_speaks_only_the_vocabulary(project):
    # The fixture exercises every relation and node kind, and nothing outside the vocabulary.
    _, g = project
    assert {e["relation"] for n in g.nodes for _, e in g.edges(n, G.OUT)} == set(RELATIONS)
    assert {n["kind"] for n in g.nodes.values()} == set(KINDS)
    externals = {n for n, d in g.nodes.items() if d["kind"] == Kind.EXTERNAL}
    assert externals and all(n.startswith(EXTERNAL_PREFIX) for n in externals)
    assert not any(n.startswith(EXTERNAL_PREFIX) for n in g.nodes.keys() - externals)


# --------------------------------------------------------------------------- Graph questions


def test_graph_edges_by_relation_and_direction(project):
    _, g = project
    run = "pkg.service.Service.run"
    assert [o for o, _ in g.edges(run, G.OUT, (Rel.CALLS,))] == [
        "pkg.service.Service.get", "pkg.models.Base.save", "pkg.service.helper", "pkg.db.Database.query"]
    assert [o for o, _ in g.edges(run, G.OUT, (Rel.REFERENCES,))] == ["pkg.service.Service.handle"]
    assert [o for o, _ in g.edges(run, G.IN)] == ["pkg.service.Service", "pkg.service.main"]
    helper_in = g.edges("pkg.service.helper", G.IN, (Rel.CALLS, Rel.IMPORTS))
    assert [(o, e["relation"]) for o, e in helper_in] == [
        ("app", Rel.CALLS), ("app", Rel.IMPORTS), ("pkg.service.Service.run", Rel.CALLS),
        ("pkg.service.main.inner", Rel.CALLS)]
    assert all(e["target"] == "pkg.service.helper" for _, e in helper_in)
    assert g.edges("pkg.service.helper", G.OUT) == []
    assert g.edges("no.such.node", G.IN) == []


def test_graph_edges_rejects_an_unknown_direction(project):
    # A typo must not silently read as incoming edges.
    _, g = project
    with pytest.raises(ValueError):
        g.edges("pkg.service.Service.run", "outgoing")
    with pytest.raises(ValueError):
        g.edges("no.such.node", "sideways")


def test_graph_module_members(project):
    _, g = project
    # Every definition in the module's file, in source order, with its nesting depth (1 = top level).
    assert g.members("pkg.service") == [
        ("pkg.service.Service", 1), ("pkg.service.Service.__init__", 2), ("pkg.service.Service.get", 2),
        ("pkg.service.Service.run", 2), ("pkg.service.Service.handle", 2), ("pkg.service.helper", 1),
        ("pkg.service.make", 1), ("pkg.service.main", 1), ("pkg.service.main.inner", 2),
        ("pkg.service.shadow", 1)]
    assert g.members("pkg") == []                  # __init__.py defines nothing
    assert g.members("ext:json") == []


def test_graph_knows_external_nodes(project):
    _, g = project
    assert [n for n in g.nodes if g.is_external(n)] == ["ext:json", "ext:typing"]
    assert not g.is_external("pkg.service")
    assert not g.is_external("no.such.node")


def test_shadowed_names_do_not_resolve(project):
    _, g = project
    assert not g.edges("pkg.service.shadow", G.OUT, (Rel.CALLS,))


def test_import_of_missing_submodule_does_not_recurse(tmp_path):
    # `from . import missing` with no pkg/missing.py used to loop between import and member lookup
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("from . import missing\n")
    (tmp_path / "app.py").write_text("from pkg import missing\nmissing()\n")
    _, data = build(tmp_path)
    assert not any(e["relation"] == Rel.CALLS for e in data["edges"])


# Name lookup: every README name form, one tier at a time (tiers: exact id, `file.py:name`,
# path/`.py`, dotted suffix, case-insensitive label).
@pytest.mark.parametrize("name,nid", [
    ("pkg.service.Service.run", "pkg.service.Service.run"),     # full id
    (" pkg.db ", "pkg.db"),                                     # surrounding space ignored
    ("ext:json", "ext:json"),                                   # external id, not `file:name`
    ("service.py:helper", "pkg.service.helper"),                # file.py:name, by label
    ("pkg/service.py:Service.run", "pkg.service.Service.run"),  # file.py:name, by dotted suffix
    ("./pkg/service.py:make", "pkg.service.make"),
    ("pkg/service.py", "pkg.service"),                          # path to the module
    ("db.py", "pkg.db"),
    ("src/nspkg", None),                                        # a path names files, not dirs
    ("Service.run", "pkg.service.Service.run"),                 # dotted suffix
    ("Database", "pkg.db.Database"),                            # bare name = suffix
    ("database", "pkg.db.Database"),                            # case-insensitive label
    ("APP", "app"),
])
def test_lookup_name_forms(project, name, nid):
    _, g = project
    if nid is None:
        with pytest.raises(L.NotFound):
            L.lookup(g, name)
    else:
        assert L.lookup(g, name) == nid


def _graph(nodes: dict[str, str], edges: tuple[tuple[str, str, str], ...] = ()) -> Graph:
    """A hand-made Graph: {id: kind} nodes (label = last id part), (source, relation, target) edges."""
    return Graph({
        "nodes": [{"id": n, "kind": k, "label": n.rsplit(".", 1)[-1], "file": n.replace(".", "/") + ".py",
                   "line": 1} for n, k in nodes.items()],
        "edges": [{"source": s, "relation": r, "target": t, "line": 1} for s, r, t in edges],
    })


def test_lookup_tier_precedence():
    g = _graph({"util": Kind.MODULE, "pkg.util": Kind.FUNCTION, "pkg.helpers": Kind.FUNCTION,
                "pkg.Helpers": Kind.CLASS})
    assert L.lookup(g, "util") == "util"                # exact id beats the dotted suffix `pkg.util`
    assert L.lookup(g, "helpers") == "pkg.helpers"      # dotted suffix beats the label of `pkg.Helpers`
    with pytest.raises(L.Ambiguous) as exc:             # labels count only when no suffix matches
        L.lookup(g, "HELPERS")
    assert exc.value.candidates == ["pkg.Helpers", "pkg.helpers"]


def test_lookup_ambiguity_ranks_by_degree_then_id():
    # a.f has two `contains` edges, which don't count; b.f and c.f tie on one edge each.
    g = _graph({"a": Kind.MODULE, "a.f": Kind.FUNCTION, "a.f.g": Kind.FUNCTION, "b.f": Kind.FUNCTION,
                "c.f": Kind.FUNCTION, "x": Kind.FUNCTION},
               (("a", Rel.CONTAINS, "a.f"), ("a.f", Rel.CONTAINS, "a.f.g"), ("x", Rel.CALLS, "c.f"),
                ("b.f", Rel.REFERENCES, "x")))
    with pytest.raises(L.Ambiguous) as exc:
        L.lookup(g, "f")
    assert (exc.value.name, exc.value.kind, exc.value.candidates) == ("f", None, ["b.f", "c.f", "a.f"])


def test_lookup_kind_filter():
    # outline asks for a module only: a function with the module's name must not hijack it.
    g = _graph({"pkg.tool": Kind.MODULE, "pkg.cli.tool": Kind.FUNCTION})
    with pytest.raises(L.Ambiguous):
        L.lookup(g, "tool")
    assert L.lookup(g, "tool", Kind.MODULE) == "pkg.tool"
    assert L.lookup(g, "tool", Kind.FUNCTION) == "pkg.cli.tool"
    with pytest.raises(L.NotFound) as exc:     # the filter applies within the best tier only
        L.lookup(g, "pkg.cli.tool", Kind.MODULE)
    assert exc.value.kind == Kind.MODULE


def test_lookup_ambiguity_in_the_project(project):
    _, g = project
    with pytest.raises(L.Ambiguous) as exc:
        L.lookup(g, "validate")
    assert exc.value.candidates == ["pkg.models.Base.validate", "pkg.models.User.validate"]


@pytest.mark.parametrize("name,closest", [
    ("Service.rnu", ["pkg.service.Service", "pkg.service", "pkg.service.make", "pkg.service.Service.run",
                     "pkg.service.main", "pkg.service.helper", "pkg.service.Service.get",
                     "pkg.service.Service.handle"]),    # a typo: the 8 best near misses (of 9+)
    ("databse query", ["pkg.db.Database.query"]),
    ("zzzqqq", []),                                    # nothing close at all
])
def test_lookup_not_found_lists_closest(project, name, closest):
    _, g = project
    with pytest.raises(L.NotFound) as exc:
        L.lookup(g, name)
    assert (exc.value.name, exc.value.kind, exc.value.closest) == (name, None, closest)


@pytest.fixture(scope="module")
def fresh_project(tmp_path_factory) -> Path:
    """The FILES project built once and never modified (unlike `project`, which a CLI test edits)."""
    root = tmp_path_factory.mktemp("fresh")
    write(root, FILES)
    build(root)
    return root


QUERY_OUTPUT = {
    "search database": """
        [class] pkg.db.Database  pkg/db.py:1-3
        [method] pkg.db.Database.query  pkg/db.py:2-3
            def query(self, sql)
        [method] pkg.service.Service.__init__  pkg/service.py:7-9
            def __init__(self, db: Database)
    """,
    "explain Service.run": """
        [method] pkg.service.Service.run  pkg/service.py:15-19
          def run(self)
          defined in (1):
            [class] pkg.service.Service  pkg/service.py:6-22
          calls (4):
            [method] pkg.db.Database.query  pkg/db.py:2-3  @pkg/service.py:19
            [method] pkg.models.Base.save  pkg/models.py:2-3  @pkg/service.py:17
            [method] pkg.service.Service.get  pkg/service.py:11-13  @pkg/service.py:16
            [function] pkg.service.helper  pkg/service.py:24-25  @pkg/service.py:18
          called by (1):
            [function] pkg.service.main  pkg/service.py:30-36  @pkg/service.py:31
          references (1):
            [method] pkg.service.Service.handle  pkg/service.py:21-22  @pkg/service.py:18
    """,
    "explain models.py:Base": """
        [class] pkg.models.Base  pkg/models.py:1-6
          class Base
          contains (2):
            [method] pkg.models.Base.save  pkg/models.py:2-3
            [method] pkg.models.Base.validate  pkg/models.py:5-6
          defined in (1):
            [module] pkg.models  pkg/models.py
          subclassed by (1):
            [class] pkg.models.User  pkg/models.py:8-10
    """,
    "callers Database.query -d 2": """
        [method] pkg.db.Database.query  pkg/db.py:2-3
          [method] pkg.service.Service.get  pkg/service.py:11-13
            [method] pkg.service.Service.run  pkg/service.py:15-19
          pkg.service.Service.run  (seen)
    """,
    "callees Service.run": """
        [method] pkg.service.Service.run  pkg/service.py:15-19
          [method] pkg.db.Database.query  pkg/db.py:2-3
          [method] pkg.models.Base.save  pkg/models.py:2-3
          [method] pkg.service.Service.get  pkg/service.py:11-13
          [method] pkg.service.Service.handle  pkg/service.py:21-22 (references)
          [function] pkg.service.helper  pkg/service.py:24-25
    """,
    "affected Base.validate": """
        [method] pkg.models.Base.validate  pkg/models.py:5-6
          5 dependents in 3 files (depth <= 3)
          1 calls        [method] pkg.models.Base.save  pkg/models.py:2-3
          1 calls        [method] pkg.models.User.validate  pkg/models.py:9-10
          2 calls        [module] app  app.py
          2 calls        [method] pkg.service.Service.run  pkg/service.py:15-19
          3 calls        [function] pkg.service.main  pkg/service.py:30-36
        files: app.py, pkg/models.py, pkg/service.py
    """,
    "affected Database": """
        [class] pkg.db.Database  pkg/db.py:1-3
          2 dependents in 1 files (depth <= 3)
          1 imports      [module] pkg.service  pkg/service.py
          1 calls        [method] pkg.service.Service.__init__  pkg/service.py:7-9
        files: pkg/service.py
    """,
    "path app Database.query": """
        3 hops
        [module] app  app.py
          --calls-->
        [method] pkg.models.Base.save  pkg/models.py:2-3
          <--calls--
        [method] pkg.service.Service.run  pkg/service.py:15-19
          --calls-->
        [method] pkg.db.Database.query  pkg/db.py:2-3
    """,
    "path --directed main Database.query": """
        2 hops
        [function] pkg.service.main  pkg/service.py:30-36
          --calls-->
        [method] pkg.service.Service.run  pkg/service.py:15-19
          --calls-->
        [method] pkg.db.Database.query  pkg/db.py:2-3
    """,
    "path --directed app Database.query": """
        No path from app to pkg.db.Database.query.
    """,
    "path app app": """
        0 hops
        [module] app  app.py
    """,
    "outline pkg/service.py": """
        [module] pkg.service  pkg/service.py
          imports: ext:typing, pkg.db, pkg.db.Database, pkg.models.User
              6  class Service
                7  def __init__(self, db: Database)
               11  def get(self) -> User
               15  def run(self)
               21  def handle(self)
             24  def helper(cb)
             27  def make() -> 'Service'
             30  def main()
               35  def inner()
             38  def shadow()
    """,
}


@pytest.mark.parametrize("command", QUERY_OUTPUT)
def test_query_output_is_exact(fresh_project, monkeypatch, capsys, command):
    monkeypatch.chdir(fresh_project)
    main(command.split())
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == textwrap.dedent(QUERY_OUTPUT[command]).lstrip("\n")


def _cli_graph(root: Path, case: str) -> Path:
    """A graph file under root that makes the CLI hit `case`."""
    write(root, {"m.py": "def f():\n    pass\n"})
    path, data = build(root)
    if case == "unreadable":
        path.write_text("{not json")
    elif case == "foreign":
        path.write_text(json.dumps({"nodes": [], "edges": []}))
    elif case == "old schema":
        data["meta"]["schema"] = 0
        path.write_text(json.dumps(data))
    return path


CLI_OPEN_FAILURES = {
    "unreadable": "code-graph: cannot read {path}: Expecting property name enclosed in double quotes: "
                  "line 1 column 2 (char 1)",
    "foreign": "code-graph: {path} was not written by code-graph. Run `code-graph build DIR` to replace it, "
               "or pass --graph.",
    "old schema": "code-graph: {path} uses an older graph format. Run `code-graph build DIR` or drop --no-refresh.",
}


@pytest.mark.parametrize("case", CLI_OPEN_FAILURES)
def test_cli_open_failure_messages(tmp_path, case):
    path = _cli_graph(tmp_path, case)
    with pytest.raises(SystemExit) as exc:
        main(["--graph", str(path), "--no-refresh", "search", "f"])
    assert exc.value.code == CLI_OPEN_FAILURES[case].format(path=path)


CLI_LOOKUP_FAILURES = {
    "explain validate": """
        code-graph: 'validate' is ambiguous (2 matches); pass one id:
          [method] pkg.models.Base.validate  pkg/models.py:5-6
          [method] pkg.models.User.validate  pkg/models.py:9-10
    """,
    "callers databse.query": """
        code-graph: no node named 'databse.query'. Closest:
          [method] pkg.db.Database.query  pkg/db.py:2-3
    """,
    "outline nothere.py": """
        code-graph: no module named 'nothere.py'.
    """,
}


@pytest.mark.parametrize("command", CLI_LOOKUP_FAILURES)
def test_cli_lookup_failure_messages(fresh_project, monkeypatch, command):
    monkeypatch.chdir(fresh_project)
    with pytest.raises(SystemExit) as exc:
        main(command.split())
    assert exc.value.code == textwrap.dedent(CLI_LOOKUP_FAILURES[command]).strip()


def test_cli_no_graph_message(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(["search", "f"])
    assert exc.value.code == "code-graph: no code-graph-out/graph.json here or above. Run `code-graph build [DIR]` first."


def test_cli_reports_rebuilding_on_stderr(tmp_path, monkeypatch, capsys):
    _cli_graph(tmp_path, "old schema")
    monkeypatch.chdir(tmp_path)
    main(["search", "f"])
    captured = capsys.readouterr()
    assert captured.err == "code-graph: graph is out of date, rebuilding...\n"
    assert "m.f" in captured.out


def _rebuilds(path: Path, **kw) -> tuple[Graph, list[Path]]:
    """open_graph(path), plus the paths it reported rebuilding."""
    seen: list[Path] = []
    return G.open_graph(path, on_rebuild=seen.append, **kw), seen


def test_stale_custom_named_graph_is_rebuilt_in_place(tmp_path):
    write(tmp_path, {"m.py": "def f():\n    pass\n"})
    custom = tmp_path / "elsewhere" / "custom.json"
    build(tmp_path, custom)
    (tmp_path / "n.py").write_text("def g():\n    pass\n")
    g, seen = _rebuilds(custom)
    assert seen == [custom] and "n.g" in g.nodes
    assert not (custom.parent / "graph.json").exists()
    g, seen = _rebuilds(custom)
    assert seen == [] and "n.g" in g.nodes


def test_open_without_a_graph(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(G.NoGraph):
        G.open_graph()
    with pytest.raises(G.NoGraph) as exc:
        G.open_graph(tmp_path / "missing.json")
    assert exc.value.path == tmp_path / "missing.json"


def test_open_finds_nearest_graph_above_cwd(tmp_path, monkeypatch):
    write(tmp_path, {"pkg/m.py": "def f():\n    pass\n"})
    build(tmp_path)
    monkeypatch.chdir(tmp_path / "pkg")
    assert "pkg.m.f" in G.open_graph().nodes


def test_open_unreadable_graph(tmp_path):
    path = tmp_path / "graph.json"
    path.write_text("{not json")
    with pytest.raises(G.Unreadable) as exc:
        G.open_graph(path)
    assert exc.value.path == path and exc.value.detail


@pytest.mark.parametrize("data", [{"nodes": [], "edges": []}, {"nodes": [], "links": [], "graph": {}}, []])
def test_open_foreign_graph_is_left_untouched(tmp_path, data):
    write(tmp_path, {"m.py": "def f():\n    pass\n"})
    path = tmp_path / "code-graph-out" / "graph.json"
    path.parent.mkdir()
    path.write_text(text := json.dumps(data))
    with pytest.raises(G.ForeignGraph) as exc:
        G.open_graph(path)
    assert exc.value.path == path
    assert path.read_text() == text


def test_open_old_schema(tmp_path):
    write(tmp_path, {"m.py": "def f():\n    pass\n"})
    path, data = build(tmp_path)
    data["meta"]["schema"] = 0
    path.write_text(text := json.dumps(data))
    with pytest.raises(G.OldSchema) as exc:
        G.open_graph(path, refresh=False)
    assert exc.value.path == path and path.read_text() == text
    g, seen = _rebuilds(path)
    assert seen == [path] and "m.f" in g.nodes
    assert json.loads(path.read_text())["meta"]["schema"] == G.SCHEMA


def _add(root: Path) -> None:
    (root / "n.py").write_text("def g():\n    pass\n")


def _edit(root: Path) -> None:
    (root / "m.py").write_text("def g():\n    pass\n")
    os.utime(root / "m.py", ns=(1, 1))  # a distinct mtime even on coarse filesystem clocks


def _remove(root: Path) -> None:
    (root / "m.py").unlink()


@pytest.mark.parametrize("change, gone, new", [(_add, None, "n.g"), (_edit, "m.f", "m.g"), (_remove, "m.f", None)])
def test_open_rebuilds_a_stale_graph(tmp_path, change, gone, new):
    write(tmp_path, {"m.py": "def f():\n    pass\n", "keep.py": "def k():\n    pass\n"})
    path, _ = build(tmp_path)
    assert _rebuilds(path)[1] == []
    change(tmp_path)
    assert "m.f" in G.open_graph(path, refresh=False).nodes
    g, seen = _rebuilds(path)
    assert seen == [path]
    assert gone not in g.nodes and (new is None or new in g.nodes) and "keep.k" in g.nodes
    assert _rebuilds(path)[1] == []


def test_update_alias_builds(tmp_path):
    write(tmp_path, {"m.py": "def f():\n    pass\n"})
    main(["update", str(tmp_path)])
    assert (tmp_path / "code-graph-out" / "graph.json").is_file()
    main(["build", str(tmp_path), "--out", str(tmp_path / "out")])
    assert (tmp_path / "out" / "graph.json").is_file()


def test_unparsable_file_is_skipped(tmp_path, monkeypatch):
    real = X.ast.parse

    def parse(source, filename="<unknown>", *args, **kwargs):
        if filename == "gen.py":
            raise RecursionError("maximum recursion depth exceeded")
        return real(source, filename, *args, **kwargs)

    monkeypatch.setattr(X.ast, "parse", parse)
    write(tmp_path, {"gen.py": "x = 1\n", "ok.py": "def f():\n    pass\n"})
    _, data = build(tmp_path)
    assert any(e.startswith("gen.py:") for e in data["errors"])
    assert "ok.f" in {n["id"] for n in data["nodes"]}


def _alias_chain(length: int, use: int) -> str:
    """y.py: a0 = Foo(), then a1 = a0 ... a<length> = a<length-1>, and g() calling a<use>.go()."""
    aliases = "\n".join(f"a{i} = a{i - 1}" for i in range(1, length + 1))
    return (f"class Foo:\n    def go(self):\n        pass\n\na0 = Foo()\n{aliases}\n\n"
            f"def g():\n    a{use}.go()\n")


@pytest.mark.parametrize("importer", ["x.py", "z.py"])   # sorts before / after y.py
def test_resolution_does_not_depend_on_file_order(tmp_path, importer):
    g = make(tmp_path, {
        "y.py": _alias_chain(15, use=6),
        importer: "from y import a15, a8\n\ndef h():\n    a15.go()\n\ndef k():\n    a8.go()\n",
    })
    mod = importer.removesuffix(".py")
    assert has(g, "y.g", Rel.CALLS, "y.Foo.go"), Q.explain(g, "y.g")
    assert has(g, f"{mod}.k", Rel.CALLS, "y.Foo.go"), Q.explain(g, f"{mod}.k")
    assert not has(g, f"{mod}.h", Rel.CALLS, "y.Foo.go"), Q.explain(g, f"{mod}.h")   # past the budget


# The resolver's recursion budget (_MAX_DEPTH) pinned as alias hops: a chain of 10 resolves inside its
# own module and one of 11 does not; through a `from y import` one hop is spent on the import.
@pytest.mark.parametrize("hops,resolves", [(10, True), (11, False)])
def test_alias_chain_budget_in_module(tmp_path, hops, resolves):
    g = make(tmp_path, {"y.py": _alias_chain(hops, use=hops)})
    assert has(g, "y.g", Rel.CALLS, "y.Foo.go") is resolves, Q.explain(g, "y.g")


@pytest.mark.parametrize("hops,resolves", [(9, True), (10, False)])
def test_alias_chain_budget_through_import(tmp_path, hops, resolves):
    g = make(tmp_path, {
        "y.py": _alias_chain(hops, use=0),
        "x.py": f"from y import a{hops}\n\ndef h():\n    a{hops}.go()\n",
    })
    assert has(g, "x.h", Rel.CALLS, "y.Foo.go") is resolves, Q.explain(g, "x.h")


def test_relative_import_beyond_top_package(tmp_path):
    g = make(tmp_path, {
        "a/__init__.py": "",
        "a/b/__init__.py": "",
        "a/b/c.py": "from .... import x\nfrom .. import b\n",
    })
    assert not has(g, "a.b.c", Rel.IMPORTS, "a")
    assert has(g, "a.b.c", Rel.IMPORTS, "a.b")


def test_class_and_function_with_same_name_stay_apart(tmp_path):
    g = make(tmp_path, {"m.py": """
        from typing import TYPE_CHECKING

        if TYPE_CHECKING:
            class Foo:
                pass
        else:
            def Foo(x):
                def inner():
                    pass
    """})
    assert g.nodes["m.Foo"]["kind"] == Kind.CLASS
    assert g.nodes["m.Foo@7"]["kind"] == Kind.FUNCTION
    assert "m.Foo@7.inner" in g.nodes
    assert "m.Foo.inner" not in g.nodes


def test_import_prefers_importers_sys_path_root(tmp_path):
    use = "import helpers\n\ndef g():\n    helpers.f()\n"
    g = make(tmp_path, {
        "src1/helpers.py": "def f():\n    pass\n",
        "src2/helpers.py": "def f():\n    pass\n",
        "src1/pkg/__init__.py": use,
        "src1/pkg/mod.py": use,
    })
    for src in ("src1.pkg.g", "src1.pkg.mod.g"):
        assert has(g, src, Rel.CALLS, "src1.helpers.f"), Q.explain(g, src)
        assert not has(g, src, Rel.CALLS, "src2.helpers.f")


def test_skipped_dirs(tmp_path):
    write(tmp_path, {
        "myapp/__init__.py": "",
        "myapp/build/__init__.py": "def compile():\n    pass\n",
        "build/lib/x.py": "",
        "venv/pyvenv.cfg": "",
        "venv/lib/y.py": "",
        "myenv/pyvenv.cfg": "",
        "myenv/z.py": "",
    })
    files = {p.relative_to(tmp_path).as_posix() for p in X.collect_files(tmp_path)}
    assert files == {"myapp/__init__.py", "myapp/build/__init__.py"}


def test_local_file_does_not_shadow_stdlib(tmp_path):
    g = make(tmp_path, {
        "compat/os/path.py": "def join():\n    pass\n",
        "app.py": "import os.path\n\nos.path.join()\n",
    })
    assert has(g, "app", Rel.IMPORTS, "ext:os")
    assert not has(g, "app", Rel.CALLS, "compat.os.path.join")


def test_star_import_of_itself(tmp_path):
    g = make(tmp_path, {
        "pkg/__init__.py": "from pkg import *\nfrom .sub import *\n",
        "pkg/sub.py": "def f():\n    pass\n",
        "app.py": "from pkg import f, missing\n\nf()\nmissing()\n",
    })
    assert has(g, "app", Rel.CALLS, "pkg.sub.f")
    assert not any("missing" in t for t, _ in g.edges("app", G.OUT))


def test_module_id_collision_keeps_path_id_with_real_label(tmp_path):
    # foo.py and foo/__init__.py are both module `foo`: the later file falls back to its path as id,
    # but is still labelled by its module name, not by the `py` of its path.
    g = make(tmp_path, {
        "foo.py": "def a():\n    pass\n",
        "foo/__init__.py": "def b():\n    pass\n",
    })
    assert g.nodes["foo"]["label"] == "foo"
    assert g.nodes["foo/__init__.py"]["kind"] == Kind.MODULE
    assert g.nodes["foo/__init__.py"]["label"] == "foo"
    assert has(g, "foo/__init__.py", Rel.CONTAINS, "foo/__init__.py.b")


def test_call_supersedes_reference_between_same_pair(tmp_path):
    # g is referenced both before and after it is called: the pair gets a call edge, no reference edge.
    g = make(tmp_path, {"m.py": """
        def g():
            pass

        def f():
            cb = g
            g()
            return [g]

        def r():
            return g
    """})
    assert has(g, "m.f", Rel.CALLS, "m.g")
    assert not has(g, "m.f", Rel.REFERENCES, "m.g")
    assert has(g, "m.r", Rel.REFERENCES, "m.g")
