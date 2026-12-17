## code-graph

This repo is code-graph: a Python-only code graph for agents (see README.md).

- The repo is a skill: `skills/code-graph/SKILL.md` plus the package in `skills/code-graph/code_graph/` (extract → graph → query → cli)
- Use the tool on itself for structure questions: `PYTHONPATH=skills/code-graph python -m code_graph outline skills/code-graph/code_graph/extract.py`,
  `python -m code_graph callers NAME`, `python -m code_graph affected NAME`. Do not use the graph as
  evidence when the task concerns the graph's correctness itself.
- New resolution behaviour needs a case in `tests/test_code_graph.py`. Run `pytest` (or
  `uv run --no-project --with pytest python -m pytest`).

## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary (needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `GLOSSARY.md` + `docs/adr/`. See `docs/agents/domain.md`.
