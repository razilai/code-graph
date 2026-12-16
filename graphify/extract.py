"""Python source tree -> code graph (nodes + edges). Standard library only.

`extract` runs three steps. The module index (`_ModuleIndex`) names every file as a
module. Parsing (`_FileParser`) turns each file into `Scope` records: modules, classes
and functions, the names each scope binds, and the raw call / reference sites in it.
Emitting runs one rule per edge relation (`_EDGE_RULES`) over the scopes, resolving
names across files with `_Resolver`: Python's scoping rules (local -> enclosing ->
module -> imports) plus light type inference (`x = Foo()`, `x: Foo`, `self.x = Foo()`,
return annotations, `super()`).

Edge relations (names defined in graphify.vocabulary):
    contains      module/class/function -> the definition nested directly in it
    imports       module -> module or symbol it imports (or ext:<pkg> when external)
    calls         function/method/class/module -> function/method/class it calls
    references    same, for a non-call use (callbacks, type annotations, aliases)
    inherits      class -> base class
    overrides     method -> the base-class method it overrides
    decorated_by  function/class -> its decorator
"""
from __future__ import annotations

import ast
import os
import sys
import warnings
from collections import defaultdict
from collections.abc import Container, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from graphify.vocabulary import EXTERNAL_PREFIX, Kind, Rel

SKIP_DIRS = {"__pycache__", "node_modules", "site-packages", "graphify-out"}
OUTPUT_DIRS = {"venv", "env", "build", "dist"}   # skipped unless they are packages

# A name chain such as ("self", "db", "query"). The head may instead be
# ("call", <parts>) for the result of a call, or "super()".
Parts = tuple

# The resolver's recursion budget, in steps (about 12 alias hops); private to _Resolver.
_MAX_DEPTH = 24
_BASES_DEPTH = 1   # where base-class expressions start counting (one step in, as always)


# Bindings: what one statement binds a name to, as recorded by pass 1. A name may carry
# several (one per assignment); the resolver keeps the result they all agree on.

@dataclass(frozen=True)
class _Def:
    """A def or class statement; `qualname` is the scope it defines."""
    qualname: str


@dataclass(frozen=True)
class _SelfParam:
    """A method's first parameter: `self` (an instance of cls) or `cls` (the class itself)."""
    cls: str
    instance: bool


@dataclass(frozen=True)
class _Import:
    """`import dotted` / `from ... import`, with the relative-import level."""
    dotted: str
    level: int


@dataclass(frozen=True)
class _Value:
    """Assigned the value of a name chain: `x = Foo()`, `x = a.b`."""
    parts: Parts


@dataclass(frozen=True)
class _Ann:
    """Annotated with a class: `x: Foo`, a parameter `x: Foo`; the name holds an instance."""
    parts: Parts


@dataclass(frozen=True)
class _Unknown:
    """Bound to something the resolver cannot follow (loop target, except-as, ...)."""


@dataclass(frozen=True)
class _NoneValue:
    """Assigned `None`: ignored when the name's other bindings agree."""


_Binding = _Def | _SelfParam | _Import | _Value | _Ann | _Unknown | _NoneValue
_AttrBinding = _Value | _Ann   # a class attribute's binding, with the scope it was assigned in


# Refs: what the resolver says a name chain denotes. Used in sets and memo keys.

@dataclass(frozen=True)
class _Sym:
    """The definition (module, class, function or method) with this qualname itself."""
    qualname: str


@dataclass(frozen=True)
class _Inst:
    """An instance of the class `cls`."""
    cls: str


@dataclass(frozen=True)
class _Super:
    """`super()` inside a method of `cls`: members come from the rest of its MRO."""
    cls: str


@dataclass(frozen=True)
class _Ns:
    """A namespace package `dotted`, as imported by the module `importer`."""
    dotted: str
    importer: str


@dataclass(frozen=True)
class _Ext:
    """A module outside the project, by top-level package name."""
    name: str


_Ref = _Sym | _Inst | _Super | _Ns | _Ext


def collect_files(root: Path) -> list[Path]:
    """Every .py file under root, skipping hidden, virtualenv and build dirs."""
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not _skip_dir(Path(dirpath) / d))
        out.extend(Path(dirpath) / f for f in sorted(filenames) if f.endswith(".py"))
    return out


def _skip_dir(d: Path) -> bool:
    name = d.name
    return (
        name in SKIP_DIRS or name.startswith(".") or name.endswith(".egg-info")
        or (name in OUTPUT_DIRS and not (d / "__init__.py").exists())
        or (d / "pyvenv.cfg").exists()
    )


@dataclass
class Scope:
    qualname: str
    kind: str                      # module | class | function | method
    name: str
    file: str
    line: int
    end_line: int
    parent: str | None = None      # lexical parent scope
    doc: str = ""
    signature: str = ""
    bindings: dict[str, list[_Binding]] = field(default_factory=lambda: defaultdict(list))
    outer_names: dict[str, str] = field(default_factory=dict)   # name -> "global" | "nonlocal"
    calls: list[tuple[Parts, int]] = field(default_factory=list)
    refs: list[tuple[Parts, int]] = field(default_factory=list)
    decorators: list[tuple[Parts, int]] = field(default_factory=list)
    returns: Parts | None = None
    # class only
    bases: list[Parts] = field(default_factory=list)
    attrs: dict[str, list[tuple[_AttrBinding, str]]] = field(default_factory=lambda: defaultdict(list))
    # module only
    imports: list[tuple[str, int, int]] = field(default_factory=list)   # (dotted, level, line)
    star_imports: list[tuple[str, int]] = field(default_factory=list)
    is_package: bool = False

    def defined(self, name: str) -> str | None:
        """The scope the last def/class statement binding name here defines, if any."""
        defs = [b.qualname for b in self.bindings.get(name, ()) if isinstance(b, _Def)]
        return defs[-1] if defs else None

    def self_class(self, name: str) -> str | None:
        """The class whose instance name is, when its first binding here is a method's `self`."""
        bindings = self.bindings.get(name)
        first = bindings[0] if bindings else None
        return first.cls if isinstance(first, _SelfParam) and first.instance else None

    def add_attr(self, name: str, binding: _AttrBinding, ctx: str) -> None:
        """Record a class attribute assignment, written in scope ctx."""
        self.attrs[name].append((binding, ctx))


# --------------------------------------------------------------------------- pass 1


def expr_parts(e: ast.AST) -> Parts | None:
    """`a.b.c` -> ("a","b","c"); `f(x).m` -> (("call",("f",)),"m"); else None."""
    if isinstance(e, ast.Name):
        return (e.id,)
    if isinstance(e, ast.Attribute):
        p = expr_parts(e.value)
        return p + (e.attr,) if p else None
    if isinstance(e, ast.Call):
        p = expr_parts(e.func)
        if p is None:
            return None
        if p == ("super",):
            return ("super()",)
        return (("call", p),)
    return None


def annotation_parts(e: ast.AST | None) -> Parts | None:
    """Class named by a type annotation, unwrapping Optional/Union/X | None/"X"."""
    if e is None:
        return None
    if isinstance(e, ast.Constant) and isinstance(e.value, str):
        try:
            return annotation_parts(ast.parse(e.value, mode="eval").body)
        except SyntaxError:
            return None
    if isinstance(e, ast.BinOp) and isinstance(e.op, ast.BitOr):
        for side in (e.left, e.right):
            if not (isinstance(side, ast.Constant) and side.value is None):
                return annotation_parts(side)
        return None
    if isinstance(e, ast.Subscript):
        head = expr_parts(e.value)
        if head and head[-1] in ("Optional", "Union", "Annotated", "ClassVar", "Final"):
            inner = e.slice.elts[0] if isinstance(e.slice, ast.Tuple) else e.slice
            return annotation_parts(inner)
        return None
    if isinstance(e, (ast.Name, ast.Attribute)):
        return expr_parts(e)
    return None


def _clip(text: str, width: int = 200) -> str:
    return text if len(text) <= width else text[: width - 3] + "..."


def _first_line(text: str | None) -> str:
    return _clip(text.strip().splitlines()[0].strip(), 160) if text else ""


def _target_names(t: ast.AST) -> list[str]:
    if isinstance(t, ast.Name):
        return [t.id]
    if isinstance(t, (ast.Tuple, ast.List)):
        return [n for e in t.elts for n in _target_names(e)]
    if isinstance(t, ast.Starred):
        return _target_names(t.value)
    return []


class _FileParser:
    def __init__(self, module_id: str, module: _ModuleFile, tree: ast.Module):
        self.scopes: dict[str, Scope] = {}
        end = max((getattr(n, "end_lineno", 1) or 1 for n in tree.body), default=1)
        self.module = self._add(Scope(
            qualname=module_id, kind=Kind.MODULE, name=module.name,
            file=module.rel, line=1, end_line=end, doc=_first_line(ast.get_docstring(tree)),
            is_package=module.is_package,
        ))
        self.visit_body(tree.body, self.module)

    def _add(self, scope: Scope) -> Scope:
        existing = self.scopes.get(scope.qualname)
        if existing is not None and existing.kind != scope.kind:
            # a class and a function under one name (e.g. TYPE_CHECKING fallbacks): keep both
            scope.qualname = f"{scope.qualname}@{scope.line}"
            existing = self.scopes.get(scope.qualname)
        if existing is not None:   # redefinition (property setter, conditional def): merge
            return existing
        self.scopes[scope.qualname] = scope
        return scope

    # statements -------------------------------------------------------------

    def visit_body(self, stmts: list[ast.stmt], scope: Scope) -> None:
        for s in stmts:
            self.visit_stmt(s, scope)

    def visit_stmt(self, s: ast.stmt, scope: Scope) -> None:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return self.visit_function(s, scope)
        if isinstance(s, ast.ClassDef):
            return self.visit_class(s, scope)
        if isinstance(s, ast.Import):
            for a in s.names:
                self.module.imports.append((a.name, 0, s.lineno))
                if a.asname:
                    scope.bindings[a.asname].append(_Import(a.name, 0))
                else:
                    top = a.name.split(".")[0]
                    scope.bindings[top].append(_Import(top, 0))
            return
        if isinstance(s, ast.ImportFrom):
            mod = s.module or ""
            for a in s.names:
                if a.name == "*":
                    self.module.star_imports.append((mod, s.level))
                    self.module.imports.append((mod, s.level, s.lineno))
                    continue
                full = f"{mod}.{a.name}" if mod else a.name
                self.module.imports.append((full, s.level, s.lineno))
                scope.bindings[a.asname or a.name].append(_Import(full, s.level))
            return
        if isinstance(s, ast.Global):
            scope.outer_names.update(dict.fromkeys(s.names, "global"))
            return
        if isinstance(s, ast.Nonlocal):
            scope.outer_names.update(dict.fromkeys(s.names, "nonlocal"))
            return

        if isinstance(s, ast.Assign):
            for t in s.targets:
                self.bind(t, s.value, scope)
        elif isinstance(s, ast.AnnAssign):
            self.bind(s.target, s.annotation, scope, annotated=True)
        elif isinstance(s, (ast.AugAssign, ast.For, ast.AsyncFor)):
            self.bind(s.target, None, scope)
        elif isinstance(s, (ast.With, ast.AsyncWith)):
            for item in s.items:
                if item.optional_vars is not None:
                    self.bind(item.optional_vars, item.context_expr, scope)
        elif isinstance(s, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            for h in s.handlers:
                if h.name:
                    scope.bindings[h.name].append(_Unknown())

        for value in ast.iter_child_nodes(s):
            self.visit_child(value, scope)

    def visit_child(self, v: ast.AST, scope: Scope) -> None:
        if isinstance(v, ast.stmt):
            self.visit_stmt(v, scope)
        elif isinstance(v, ast.expr):
            self.walk_expr(v, scope)
        elif isinstance(v, ast.excepthandler):
            if v.type is not None:
                self.walk_expr(v.type, scope)
            self.visit_body(v.body, scope)
        elif isinstance(v, ast.withitem):
            self.walk_expr(v.context_expr, scope)
        elif isinstance(v, ast.match_case):
            self.visit_pattern(v.pattern, scope)
            if v.guard is not None:
                self.walk_expr(v.guard, scope)
            self.visit_body(v.body, scope)

    def visit_pattern(self, pattern: ast.pattern, scope: Scope) -> None:
        """Bind a case pattern's capture names; record the classes and values it names."""
        for p in ast.walk(pattern):
            if isinstance(p, (ast.MatchAs, ast.MatchStar)) and p.name:
                scope.bindings[p.name].append(_Unknown())
            elif isinstance(p, ast.MatchMapping):
                if p.rest:
                    scope.bindings[p.rest].append(_Unknown())
                for k in p.keys:
                    self.walk_expr(k, scope)
            elif isinstance(p, ast.MatchClass):
                self.walk_expr(p.cls, scope)
            elif isinstance(p, ast.MatchValue):
                self.walk_expr(p.value, scope)

    def bind(self, target: ast.AST, value: ast.AST | None, scope: Scope, annotated: bool = False) -> None:
        if isinstance(target, ast.Name):
            if annotated:
                p = annotation_parts(value)
                entry: _Binding = _Ann(p) if p else _Unknown()
            elif isinstance(value, ast.Constant) and value.value is None:
                entry = _NoneValue()
            else:
                p = expr_parts(value) if value is not None else None
                entry = _Value(p) if p else _Unknown()
            scope.bindings[target.id].append(entry)
            if scope.kind == Kind.CLASS and isinstance(entry, (_Value, _Ann)):
                scope.add_attr(target.id, entry, scope.qualname)
            return
        if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
            # self.x = Foo()  /  self.x: Foo = ...  inside a method
            cls = scope.self_class(target.value.id) if scope.kind == Kind.METHOD else None
            if cls and value is not None:
                p = annotation_parts(value) if annotated else expr_parts(value)
                if p:
                    self.scopes[cls].add_attr(target.attr, _Ann(p) if annotated else _Value(p), scope.qualname)
            return
        for name in _target_names(target):
            scope.bindings[name].append(_Unknown())

    # definitions ------------------------------------------------------------

    def _decorators(self, node, parent: Scope, scope: Scope) -> list[str]:
        names = []
        for d in node.decorator_list:
            fn = d.func if isinstance(d, ast.Call) else d
            p = expr_parts(fn)
            if p:
                scope.decorators.append((p, d.lineno))
                names.append(p[-1] if isinstance(p[-1], str) else "")
            if isinstance(d, ast.Call):
                for a in [*d.args, *(k.value for k in d.keywords)]:
                    self.walk_expr(a, parent)
        return names

    def visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, parent: Scope) -> None:
        kind = Kind.METHOD if parent.kind == Kind.CLASS else Kind.FUNCTION
        qn = f"{parent.qualname}.{node.name}"
        args = node.args
        sig = f"{'async ' if isinstance(node, ast.AsyncFunctionDef) else ''}def {node.name}({ast.unparse(args)})"
        if node.returns is not None:
            sig += f" -> {ast.unparse(node.returns)}"
        scope = self._add(Scope(
            qualname=qn, kind=kind, name=node.name, file=self.module.file, line=node.lineno,
            end_line=node.end_lineno or node.lineno, parent=parent.qualname,
            doc=_first_line(ast.get_docstring(node)), signature=_clip(sig),
            returns=annotation_parts(node.returns),
        ))
        parent.bindings[node.name].append(_Def(scope.qualname))
        decos = self._decorators(node, parent, scope)

        params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
        params += [a for a in (args.vararg, args.kwarg) if a is not None]
        has_self = kind == Kind.METHOD and "staticmethod" not in decos and bool(args.posonlyargs or args.args)
        on_instance = not ("classmethod" in decos or node.name in ("__new__", "__init_subclass__"))
        for i, a in enumerate(params):
            if i == 0 and has_self:
                scope.bindings[a.arg].append(_SelfParam(parent.qualname, instance=on_instance))
                continue
            ann = annotation_parts(a.annotation)
            scope.bindings[a.arg].append(_Ann(ann) if ann else _Unknown())
            if a.annotation is not None:
                self.walk_expr(a.annotation, scope)
        if node.returns is not None:
            self.walk_expr(node.returns, scope)
        for d in [*args.defaults, *(d for d in args.kw_defaults if d is not None)]:
            self.walk_expr(d, parent)
        self.visit_body(node.body, scope)

    def visit_class(self, node: ast.ClassDef, parent: Scope) -> None:
        qn = f"{parent.qualname}.{node.name}"
        bases = [p for p in (expr_parts(b) for b in node.bases) if p]
        sig = f"class {node.name}({', '.join(ast.unparse(b) for b in node.bases)})" if node.bases else f"class {node.name}"
        scope = self._add(Scope(
            qualname=qn, kind=Kind.CLASS, name=node.name, file=self.module.file, line=node.lineno,
            end_line=node.end_lineno or node.lineno, parent=parent.qualname,
            doc=_first_line(ast.get_docstring(node)), signature=_clip(sig), bases=bases,
        ))
        parent.bindings[node.name].append(_Def(scope.qualname))
        self._decorators(node, parent, scope)
        self.visit_body(node.body, scope)

    # expressions ------------------------------------------------------------

    def walk_expr(self, root: ast.AST, scope: Scope, masked: frozenset = frozenset()) -> None:
        stack: list[tuple[ast.AST, frozenset]] = [(root, masked)]
        while stack:
            n, m = stack.pop()
            if isinstance(n, ast.Call):
                p = expr_parts(n.func)
                if p is not None:
                    if not (isinstance(p[0], str) and p[0] in m):
                        scope.calls.append((p, n.lineno))
                    stack.extend((c, m) for c in _chain_inner(n.func))
                else:
                    stack.append((n.func, m))
                stack.extend((a, m) for a in n.args)
                stack.extend((k.value, m) for k in n.keywords)
                continue
            if isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load):
                p = expr_parts(n)
                if p is not None:
                    if not (isinstance(p[0], str) and p[0] in m):
                        scope.refs.append((p, n.lineno))
                    stack.extend((c, m) for c in _chain_inner(n))
                    continue
            if isinstance(n, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                inner = m | {name for g in n.generators for name in _target_names(g.target)}
                stack.extend((c, inner) for c in ast.iter_child_nodes(n))
                continue
            if isinstance(n, ast.Lambda):
                a = n.args
                names = {x.arg for x in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg] if x}
                stack.append((n.body, m | names))
                continue
            if isinstance(n, ast.NamedExpr):
                self.bind(n.target, n.value, scope)
            stack.extend((c, m) for c in ast.iter_child_nodes(n))


def _chain_inner(e: ast.AST) -> list[ast.AST]:
    """Calls nested inside a name chain, e.g. `a.b(x)` inside `a.b(x).c`."""
    out = []
    while isinstance(e, (ast.Attribute, ast.Call)):
        if isinstance(e, ast.Call):
            out.append(e)
            break
        e = e.value
    return out


# --------------------------------------------------------------------------- modules


@dataclass(frozen=True)
class _ModuleFile:
    """One source file as a module, named from its path alone."""
    path: Path
    rel: str            # posix path relative to the root
    dotted: str         # module id it maps to, unless another file or definition took it first
    canonical: str      # the name it is imported by
    is_package: bool

    @property
    def name(self) -> str:
        """The module's own last name part, its label even when its id falls back to the path."""
        return self.dotted.rsplit(".", 1)[-1]

    def module_id(self, taken: Container[str]) -> str:
        """Its id: its dotted name, or its path when an earlier file (or a definition) took that name."""
        return self.rel if self.dotted in taken else self.dotted


def _module_file(root: Path, path: Path) -> _ModuleFile:
    rel = path.relative_to(root).with_suffix("")
    parts = list(rel.parts)
    is_package = parts[-1] == "__init__"
    if is_package:
        parts.pop()
    root_is_pkg = (root / "__init__.py").exists()
    mid_parts = ([root.name] if root_is_pkg else []) + parts
    dotted = ".".join(mid_parts) or root.name

    imp = [] if is_package else [path.stem]
    d = path.parent
    while (d == root or root in d.parents) and (d / "__init__.py").exists():
        imp.insert(0, d.name)
        d = d.parent
    return _ModuleFile(path, path.relative_to(root).as_posix(), dotted, ".".join(imp) or dotted, is_package)


class _ModuleIndex:
    """The project's modules: their files, and every name an import may reach each one by."""

    def __init__(self, root: Path, files: list[Path]):
        self.files = [_module_file(root, p) for p in files]
        self.by_name: dict[str, list[str]] = defaultdict(list)
        self.canonical: dict[str, str] = {}   # module id -> import name
        self.prefixes: set[str] = set()       # namespace packages

    def register(self, m: _ModuleFile, module_id: str) -> None:
        """Make the parsed module m importable by its canonical name and by each suffix of its id."""
        self.canonical[module_id] = m.canonical
        id_parts = module_id.split(".")
        for i in range(0, len(id_parts) - len(m.canonical.split(".")) + 1):
            self._add(".".join(id_parts[i:]), module_id)
        self._add(m.canonical, module_id)

    def _add(self, name: str, module_id: str) -> None:
        if module_id not in self.by_name[name]:
            self.by_name[name].append(module_id)
        parts = name.split(".")
        self.prefixes.update(".".join(parts[:i]) for i in range(1, len(parts)))


# --------------------------------------------------------------------------- pass 2


def _unique(results: set) -> _Ref | None:
    """The single result all candidates agree on, or None."""
    return results.pop() if len(results) == 1 else None


class _Resolver:
    """What names and expressions refer to. Callers pass an expression and a context, never a
    depth: the recursion budget (_MAX_DEPTH) is kept by the private helpers, which each take the
    depth they were reached at and memoize per depth (docs/adr/0001-per-depth-resolver-memo.md)."""

    def __init__(self, scopes: dict[str, Scope], index: _ModuleIndex):
        self.scopes = scopes
        self.index = index
        self._memo: dict[tuple, _Ref | None] = {}
        self._mro: dict[str, list[str]] = {}

    def resolve_expr(self, parts: Parts, ctx: str) -> _Ref | None:
        """What the expression parts, written in scope ctx, refers to."""
        return self._expr(parts, ctx, 0)

    def resolve_qualname(self, q: str) -> _Ref | None:
        """What the absolute dotted name q (in module-id space, or 'ext:<pkg>') refers to."""
        return self._qualname(q, 0)

    def module_of(self, qn: str) -> Scope:
        s = self.scopes[qn]
        while s.parent is not None:
            s = self.scopes[s.parent]
        return s

    def is_module(self, qn: str) -> bool:
        s = self.scopes.get(qn)
        return s is not None and s.kind == Kind.MODULE

    def symbol(self, ref: _Ref | None) -> Scope | None:
        """The definition a ref names itself (not an instance of it), if any."""
        return self.scopes[ref.qualname] if isinstance(ref, _Sym) else None

    def class_of(self, ref: _Ref | None) -> str | None:
        """The class a ref names, if it is a class symbol."""
        s = self.symbol(ref)
        return s.qualname if s and s.kind == Kind.CLASS else None

    def code_target(self, ref: _Ref | None) -> str | None:
        """The definition a ref names, if it is code: a class, function or method, not a module."""
        s = self.symbol(ref)
        return s.qualname if s and s.kind != Kind.MODULE else None

    def code_targets(self, sites: list[tuple[Parts, int]], ctx: str) -> Iterator[tuple[str, int]]:
        """(target, line) for each expression site, written in scope ctx, that names code."""
        for parts, line in sites:
            t = self.code_target(self.resolve_expr(parts, ctx))
            if t:
                yield t, line

    def overridden(self, method: Scope) -> str | None:
        """The method a method overrides: the nearest definition of its name up its class's MRO."""
        for base in self.mro(method.parent)[1:]:
            found = self.scopes[base].defined(method.name)
            if found:
                return found
        return None

    def instance(self, ref: _Ref | None) -> _Inst | None:
        cls = self.class_of(ref)
        return _Inst(cls) if cls else None

    # modules / imports ------------------------------------------------------

    def find_module(self, dotted: str, importer: Scope) -> str | None:
        cands = self.index.by_name.get(dotted)
        if not cands:
            return None
        exact = [c for c in cands if self.index.canonical[c] == dotted]
        if dotted.split(".")[0] in sys.stdlib_module_names:   # a local file must not shadow the stdlib
            cands = exact
        elif len(cands) > 1:
            cands = exact or cands
        if len(cands) > 1:
            # Prefer the candidate on the importer's own sys.path root (its id minus its import name).
            own = self.index.canonical.get(importer.qualname, importer.qualname).split(".")
            here = importer.qualname.split(".")[: -len(own)]
            depth = len(dotted.split("."))
            near = [c for c in cands if c.split(".")[:-depth] == here]
            cands = near or cands
        return cands[0] if len(cands) == 1 else None

    def import_target(self, dotted: str, level: int, importer: Scope) -> str | None:
        """Absolute dotted name of an import in module-id space; 'ext:<pkg>' if external."""
        if level:
            base = importer.qualname.split(".")
            if not importer.is_package:
                base = base[:-1]
            if level - 1 > len(base):   # beyond the top-level package: ImportError in Python
                return None
            if level > 1:
                base = base[: len(base) - (level - 1)]
            return ".".join(base + ([dotted] if dotted else [])) or None
        parts = dotted.split(".")
        for i in range(len(parts), 0, -1):
            mid = self.find_module(".".join(parts[:i]), importer)
            if mid:
                return ".".join([mid, *parts[i:]])
        return EXTERNAL_PREFIX + parts[0]

    def module_prefix(self, q: str) -> str | None:
        """Longest dotted prefix of q that is a module."""
        parts = q.split(".")
        for i in range(len(parts), 0, -1):
            if self.is_module(head := ".".join(parts[:i])):
                return head
        return None

    def _qualname(self, q: str, depth: int) -> _Ref | None:
        if q.startswith(EXTERNAL_PREFIX):
            return _Ext(q.removeprefix(EXTERNAL_PREFIX))
        if depth > _MAX_DEPTH:
            return None
        key = ("qualname", q, depth)
        if key not in self._memo:
            head = self.module_prefix(q)
            ref: _Ref | None = _Sym(head) if head else None
            for attr in q.removeprefix(head or "").split(".")[1:]:
                ref = self._member(ref, attr, depth + 1) if ref else None
            self._memo[key] = ref
        return self._memo[key]

    def _star_member(self, mod: Scope, name: str, depth: int) -> _Ref | None:
        """name as found through mod's `from X import *` imports."""
        for dotted, level in mod.star_imports:
            target = self.import_target(dotted, level, mod)
            base = self._qualname(target, depth + 1) if target else None
            hit = self._member(base, name, depth + 1) if base and base != _Sym(mod.qualname) else None
            if hit:
                return hit
        return None

    # names ------------------------------------------------------------------

    def _lookup(self, name: str, ctx: str, depth: int) -> _Ref | None:
        qn: str | None = ctx
        first = True
        while qn is not None:
            sc = self.scopes[qn]
            if sc.kind == Kind.CLASS and not first:
                qn = sc.parent
                continue
            first = False
            how = sc.outer_names.get(name) if sc.kind != Kind.MODULE else None
            if how == "global":
                qn = self.module_of(qn).qualname
                continue
            if how == "nonlocal":
                qn = sc.parent
                continue
            if name in sc.bindings:
                return self._bindings(sc.bindings[name], qn, depth)
            if sc.kind == Kind.MODULE:
                return self._star_member(sc, name, depth)
            qn = sc.parent
        return None

    def _bindings(self, bindings: list[_Binding], ctx: str, depth: int) -> _Ref | None:
        return _unique({self._binding(b, ctx, depth) for b in bindings if not isinstance(b, _NoneValue)})

    def _binding(self, binding: _Binding, ctx: str, depth: int) -> _Ref | None:
        match binding:
            case _Def(qualname):
                return _Sym(qualname)
            case _SelfParam(cls, instance):
                return _Inst(cls) if instance else _Sym(cls)
            case _Import(dotted, level):
                importer = self.module_of(ctx)
                target = self.import_target(dotted, level, importer)
                if target and target.startswith(EXTERNAL_PREFIX) and dotted in self.index.prefixes:
                    return _Ns(dotted, importer.qualname)
                return self._qualname(target, depth + 1) if target else None
            case _Value(parts):
                return self._expr(parts, ctx, depth + 1)
            case _Ann(parts):
                return self.instance(self._expr(parts, ctx, depth + 1))
        return None

    def _expr(self, parts: Parts, ctx: str, depth: int) -> _Ref | None:
        # Memoized per depth: every recursive step goes one level deeper, so _MAX_DEPTH ends
        # cycles, and a result never depends on which lookup happened to run first (ADR 0001).
        if depth > _MAX_DEPTH:
            return None
        key = (parts, ctx, depth)
        if key in self._memo:
            return self._memo[key]
        head = parts[0]
        if isinstance(head, tuple):
            ref = self._call_result(self._expr(head[1], ctx, depth + 1), depth)
        elif head == "super()":
            s = self.scopes[ctx]
            ref = _Super(s.parent) if s.kind == Kind.METHOD else None
        else:
            ref = self._lookup(head, ctx, depth + 1)
        for attr in parts[1:]:
            ref = self._member(ref, attr, depth + 1) if ref else None
        self._memo[key] = ref
        return ref

    def _call_result(self, ref: _Ref | None, depth: int) -> _Inst | None:
        """Calling a class gives an instance of it; calling a function, its annotated return class."""
        s = self.symbol(ref)
        if s and s.returns:
            return self.instance(self._expr(s.returns, s.qualname, depth + 1))
        return self.instance(ref)

    # members ----------------------------------------------------------------

    def mro(self, cls: str) -> list[str]:
        if cls in self._mro:
            return self._mro[cls]
        self._mro[cls] = [cls]          # cycle guard
        out = [cls]
        for base in self.bases(cls):
            for c in self.mro(base):
                if c not in out:
                    out.append(c)
        self._mro[cls] = out
        return out

    def bases(self, cls: str) -> list[str]:
        s = self.scopes[cls]
        # Bases resolve from a fixed depth, whoever asks: the MRO is cached per class, so it must
        # not depend on how deep the first lookup that needed it was.
        found = (self.class_of(self._expr(p, s.parent or cls, _BASES_DEPTH)) for p in s.bases)
        return [b for b in found if b and b != cls]

    def _class_member(self, classes: list[str], attr: str, depth: int) -> _Ref | None:
        for c in classes:
            s = self.scopes[c]
            defined = s.defined(attr)
            if defined:
                return _Sym(defined)
            if attr in s.attrs:
                return _unique({self._binding(b, ctx, depth) for b, ctx in s.attrs[attr]})
        return None

    def _member(self, ref: _Ref, attr: str, depth: int) -> _Ref | None:
        if depth > _MAX_DEPTH:
            return None
        match ref:
            case _Ext():
                return None
            case _Ns(dotted, importer):   # namespace package (directory without __init__.py)
                return self._binding(_Import(f"{dotted}.{attr}", 0), importer, depth + 1)
            case _Super(cls):
                return self._class_member(self.mro(cls)[1:], attr, depth)
            case _Inst(cls):
                return self._class_member(self.mro(cls), attr, depth)
        s = self.symbol(ref)
        if s.kind == Kind.CLASS:
            return self._class_member(self.mro(s.qualname), attr, depth)
        if s.kind != Kind.MODULE:
            return None
        if attr in s.bindings:
            return self._bindings(s.bindings[attr], s.qualname, depth + 1)
        if self.is_module(f"{s.qualname}.{attr}"):
            return _Sym(f"{s.qualname}.{attr}")
        return self._star_member(s, attr, depth)


# --------------------------------------------------------------------------- driver


def extract(root: Path, files: list[Path] | None = None) -> dict:
    """Parse every Python file under root and return {"nodes": [...], "edges": [...], "errors": [...]}."""
    root = root.resolve()
    index = _ModuleIndex(root, collect_files(root) if files is None else files)
    scopes, errors = _parse(index)
    edges = _emit_edges(_Resolver(scopes, index))

    nodes = [_node(s) for s in scopes.values()]
    externals = sorted({e["target"] for e in edges if e["target"].startswith(EXTERNAL_PREFIX)})
    nodes += [{"id": e, "label": e.removeprefix(EXTERNAL_PREFIX), "kind": Kind.EXTERNAL} for e in externals]
    return {"nodes": nodes, "edges": edges, "errors": errors}


def _parse(index: _ModuleIndex) -> tuple[dict[str, Scope], list[str]]:
    """Every indexed file's scopes, registering each module that parses; and the files that did not."""
    scopes: dict[str, Scope] = {}
    errors: list[str] = []
    for m in index.files:
        module_id = m.module_id(scopes)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(m.path.read_bytes(), filename=m.rel)
            parsed = _FileParser(module_id, m, tree).scopes
        except (SyntaxError, ValueError, OSError, RecursionError, MemoryError) as exc:
            errors.append(f"{m.rel}: {type(exc).__name__}: {exc}")   # e.g. a deeply nested generated file
            continue
        scopes.update(parsed)
        index.register(m, module_id)
    return scopes, errors


# Edge rules: each yields one relation's (source, target, line) sites for a scope.

def _contains(r: _Resolver, s: Scope):
    if s.parent is not None:
        yield s.parent, s.qualname, s.line


def _calls(r: _Resolver, s: Scope):
    for t, line in r.code_targets(s.calls, s.qualname):
        yield s.qualname, t, line


def _references(r: _Resolver, s: Scope):
    for t, line in r.code_targets(s.refs, s.qualname):
        if t != s.qualname:
            yield s.qualname, t, line


def _decorated_by(r: _Resolver, s: Scope):
    for t, line in r.code_targets(s.decorators, s.parent or s.qualname):
        yield s.qualname, t, line


def _inherits(r: _Resolver, s: Scope):
    if s.kind == Kind.CLASS:
        for b in r.bases(s.qualname):
            yield s.qualname, b, s.line


def _overrides(r: _Resolver, s: Scope):
    if s.kind == Kind.METHOD:
        overridden = r.overridden(s)
        if overridden:
            yield s.qualname, overridden, s.line


def _imports(r: _Resolver, s: Scope):
    for dotted, level, line in s.imports:   # only modules have imports
        target = r.import_target(dotted, level, s) or ""
        if target.startswith(EXTERNAL_PREFIX):
            t = target if target != EXTERNAL_PREFIX + "__future__" else None
        else:   # `from pkg import CONSTANT` names no definition: fall back to the module
            sym = r.symbol(r.resolve_qualname(target))
            t = sym.qualname if sym else r.module_prefix(target)
        if t and t != s.qualname:
            yield s.qualname, t, line


_EDGE_RULES = (
    (Rel.CONTAINS, _contains),
    (Rel.CALLS, _calls),
    (Rel.REFERENCES, _references),
    (Rel.DECORATED_BY, _decorated_by),
    (Rel.INHERITS, _inherits),
    (Rel.OVERRIDES, _overrides),
    (Rel.IMPORTS, _imports),
)


def _emit_edges(r: _Resolver) -> list[dict]:
    """Every rule's edges, one per (source, target, relation) with its first line and site count."""
    edges: dict[tuple[str, str, str], dict] = {}
    for s in r.scopes.values():
        for rel, rule in _EDGE_RULES:
            for src, dst, line in rule(r, s):
                e = edges.setdefault((src, dst, rel), {"source": src, "target": dst, "relation": rel,
                                                       "line": line, "count": 0})
                e["count"] += 1
    return [e for key, e in edges.items() if not _superseded(key, edges)]


def _superseded(key: tuple[str, str, str], edges: dict[tuple[str, str, str], dict]) -> bool:
    """A call edge supersedes a reference edge between the same pair, whichever rule ran first."""
    src, dst, rel = key
    return rel == Rel.REFERENCES and (src, dst, Rel.CALLS) in edges


def _node(s: Scope) -> dict:
    n = {"id": s.qualname, "label": s.name, "kind": s.kind, "file": s.file, "line": s.line,
         "end_line": s.end_line, "signature": s.signature, "doc": s.doc}
    return {k: v for k, v in n.items() if v != ""}
