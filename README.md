# graphify (lite)

A stripped-down fork of [graphify](https://github.com/Graphify-Labs/graphify): it turns a **Python**
codebase into a graph of modules, classes, functions and methods, so an agent can ask
"who calls this?", "what breaks if I change it?" or "how does A reach B?" instead of
grepping and reading files.

It has no dependencies (standard library `ast` only) and needs Python 3.10 or newer. It indexes
about 100k lines in under a second.

## Install

```bash
pip install -e .          # or: uv tool install -e .
graphify build .          # writes ./graphify-out/graph.json
```

## Commands

| Command | Answers |
|---|---|
| `graphify search TEXT` | Which definitions match these words? Matches names, docstrings and signatures. |
| `graphify explain NAME` | What is this node, and what are all its edges (callers, callees, bases, importers…)? |
| `graphify callers NAME [-d N]` | Who calls this, up to N levels deep? |
| `graphify callees NAME [-d N]` | What does this call, up to N levels deep? |
| `graphify affected NAME [-d N]` | What may break if this changes: transitive callers, importers, subclasses and callers of the base method it overrides. |
| `graphify path A B [--directed]` | What is the shortest chain of edges between two nodes? |
| `graphify outline FILE` | What does this file define, with line numbers and signatures, without reading the file? |

`NAME` can be a full id (`pkg.mod.Class.method`), a dotted suffix (`Class.method`), a bare
name, `path/to/file.py`, or `file.py:name`. If a name matches more than one node, the command
lists the matching ids and stops.

Before each query, graphify checks whether any `.py` file was added, edited or deleted since the
last build (or the graph format changed). If so, it rebuilds the graph. Pass `--no-refresh` to skip this.
A `graph.json` written by upstream graphify is never overwritten automatically: queries stop and ask
you to run `graphify build`.

`graphify update` is kept as an alias of `build`. Upstream's other commands (`query`, `show`, `impact`,
`hubs`, `stats`, …) were removed.

## What the graph holds

Each node is a `module`, `class`, `function`, `method` or `external` (a third-party or stdlib
package). Nodes carry `file`, `line`, `end_line`, `signature` and the first line of the
docstring. Node ids are dotted paths taken from the file layout.

| Edge | Meaning |
|---|---|
| `contains` | module/class/function → a definition nested directly in it |
| `calls` | caller → the function, method or class it calls (calling a class means instantiating it) |
| `references` | a use that is not a call: callbacks, annotations, aliases |
| `imports` | module → the module or symbol it imports, or `ext:<pkg>` for external packages |
| `inherits` | class → base class |
| `overrides` | method → the base-class method it overrides |
| `decorated_by` | definition → its decorator |

Names are resolved with Python's scoping rules (local, enclosing, module, then imports), including
relative imports, re-exports, `*` imports and namespace packages. Receiver types are inferred from
`self`/`cls`, `super()`, `x = Cls()`, annotations (`x: Cls`, `Optional[Cls]`, params), `self.attr = …`
assignments, return annotations, and the MRO. When a name cannot be resolved with confidence, no edge
is emitted. Dynamic dispatch through untyped values is therefore missing from the graph, not guessed.

## Agent instructions

Paste this into `CLAUDE.md` / `AGENTS.md` of a project that has been built with `graphify build .`:

```markdown
## Code graph
This repo has a code graph (graphify-out/graph.json). Prefer it to grep/reading files for structure:
- `graphify outline path/to/file.py`: what a file defines, with line numbers, before reading it
- `graphify explain NAME`: a symbol's signature, callers, callees, bases and importers
- `graphify callers NAME -d 2` / `graphify callees NAME -d 2`: call trees
- `graphify affected NAME`: impact of a change, run before editing a shared function
- `graphify path A B`: how two pieces of code connect
- `graphify search WORDS`: find where to start
Read source only for the lines the graph points you to. Use grep for string literals and config keys.
```

## Layout

```
graphify/vocabulary.py  relation names, node kinds, the external-id prefix
graphify/extract.py     Python AST → scopes → resolved nodes + edges
graphify/graph.py       build / open graph.json (refreshing it), edges by direction
graphify/lookup.py      name lookup: a user-supplied name → one node id; closest matches
graphify/query.py       search, explain, call trees, affected, path, outline
graphify/cli.py         command line
tests/                  fixture project covering the resolution rules
tests/golden/           golden graph.json snapshots; .frozen-src/ is a frozen copy of the package
```

Run the tests with `pytest`. The golden snapshots are only rewritten on request: after a deliberate
change in extraction output, run `GRAPHIFY_UPDATE_GOLDEN=1 pytest -k golden` and review the diff.

## License

Apache-2.0 (see `LICENSE`, `NOTICE`). Portions remain under MIT (`LICENSE-MIT`).
