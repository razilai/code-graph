# graphify-lite

A code graph of a Python project, built from its source alone, that agents query for structure instead of reading files.

## The graph

**Graph file**:
The JSON file one build writes and later queries open: the graph's nodes, edges and a meta block recording where it was extracted from and from which files. By default `graphify-out/graph.json` under the project root.
_Avoid_: graph.json (when another name is possible), cache, index

**Stale graph**:
A graph file whose project has since gained, lost or changed a `.py` file, or that uses an older format. Opening it with refresh allowed rebuilds it into the same file.
_Avoid_: outdated, dirty

**Foreign graph**:
A file at a graph file's path that graphify-lite did not write (no meta block); it is never overwritten unasked.

**Node**:
One definition in the graph: a module, class, function or method, or an external module.

**Node kind**:
Which of those a node is: module, class, function, method or external.

**External module**:
A module imported from outside the project, kept as a single node per top-level package.
_Avoid_: third-party node, library

**Module id**:
A module's node id: its dotted name, or its file path when another file or a definition already holds that dotted name.

**Relation**:
What an edge says about its two nodes: contains, calls, references, imports, inherits, overrides, decorated_by.
_Avoid_: edge type, link type

**Relation vocabulary**:
The fixed set of relation names, node kinds and the external-id prefix that the graph file is written in and every reader speaks.

**Direction**:
Which of a node's edges a question follows: out (from the node) or in (into it).

## Extraction

**Scope**:
A module, class, function or method body as seen during parsing: the names it binds and the expression sites it contains.

**Binding**:
One way a name is bound in a scope (a def or class statement, a method's `self` or `cls`, an import, an assignment, an annotation, or something unfollowable). A name may have several.
_Avoid_: assignment, definition

**Ref**:
What a resolved name or expression refers to: a definition itself, an instance of a class, `super()` in a method, a namespace package, or an external module.
_Avoid_: target, resolution

**Module index**:
The project's modules by file, and every name an import may reach each one by.

**Resolution budget**:
How many recursive steps resolving one expression may take (about a dozen alias hops); past it, the expression resolves to nothing.

**Edge rule**:
The rule that produces one relation's edges from a scope. A calls edge supersedes a references edge between the same two nodes.

## Querying

**Name lookup**:
Turning a user-supplied name (an id, `file.py:name`, a path, a dotted suffix or a label) into exactly one node id; fails as not found or ambiguous.
_Avoid_: resolve (that is extraction's word)

**Closest matches**:
Nodes ranked by how well their name, id, doc or signature match some words: what `search` lists, and what a failed name lookup suggests.
_Avoid_: near misses
