---
name: code-graph
description: "Python code graph: who calls X, what X calls, what breaks if X changes, how A connects to B, what a file defines. Answers structural questions about a Python codebase from a prebuilt graph instead of grepping or reading whole files."
---

# /code-graph

Graph of a Python codebase: modules, classes, functions, methods, external packages, linked by `calls`, `references`, `imports`, `inherits`, `overrides`, `decorated_by`, `contains`. Pure Python 3.10+, no install: the package ships in this skill folder.

## Run

Every command uses this prefix (`${CLAUDE_SKILL_DIR}` is this skill's folder). Below, `code-graph` stands for it:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="${CLAUDE_SKILL_DIR}" python3 -m code_graph COMMAND ...
```

Run from the project root; the graph lives at `code-graph-out/graph.json` there. If `python3` is older than 3.10, use `python3.12`, `python3.11` or `uv run --no-project python`. `No module named code_graph` means `PYTHONPATH` is wrong.

## Usage

```
/code-graph                # build the graph for the current directory
/code-graph <path>         # build the graph for an existing path
/code-graph <question>     # answer a structural question from the graph
```

An argument naming an existing file or directory is a path; anything else is a question.

## Steps

1. **Build** when `code-graph-out/graph.json` is missing or the user passed a path: `code-graph build PATH` (default `.`). Done when you have reported the node, edge and file counts and every `skipped` file. If `code-graph-out/` is not gitignored, tell the user. Stop here unless a question came with it.
2. **Query** when the graph exists. Queries refresh a stale graph themselves.
3. **Answer** from the command output, then read only the source lines it points to. Done when every claim cites a `file:line` the graph returned.

With no graph and one quick lookup, `grep` is cheaper than building. Build when many questions are coming or the codebase is unfamiliar.

## Commands

| Command | Use for |
|---|---|
| `code-graph search TEXT` | Find where to start: matches names, docstrings, signatures. |
| `code-graph outline FILE` | What a file defines, with lines and signatures. Run before reading the file. |
| `code-graph explain NAME` | Signature plus every edge: callers, callees, bases, importers. |
| `code-graph callers NAME [-d N]` | Who calls this, N levels deep. |
| `code-graph callees NAME [-d N]` | What this calls, N levels deep. |
| `code-graph affected NAME [-d N]` | Blast radius: transitive callers, importers, subclasses, callers of the overridden base method. Run before editing a shared function. |
| `code-graph path A B [--directed]` | Shortest edge chain between two nodes. |

`NAME` is a full id (`pkg.mod.Class.method`), a dotted suffix (`Class.method`), a bare name, `path/file.py`, or `file.py:name`. An ambiguous name prints its candidate ids and stops; rerun with one id.

## Trust limits

An edge exists only when resolution was confident. Dynamic dispatch through untyped values, `getattr`, string lookup and runtime registration leave **no edge**.

- Empty `callers` or `affected` is a lead, not proof of no use. Run `grep -rn NAME` before calling something dead, deleting it or renaming it.
- Grep also covers string literals, config keys, comments and non-Python files.
- A `skipped` file at build time is missing from the graph.
- A `graph.json` from upstream graphify is never overwritten automatically. Ask the user before running `code-graph build` over it.
