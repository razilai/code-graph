## graphify

This repo is graphify-lite: a Python-only code graph for agents (see README.md).

- The repo is a skill: `skills/graphify/SKILL.md` plus the package in `skills/graphify/graphify/` (extract → graph → query → cli)
- Use the tool on itself for structure questions: `PYTHONPATH=skills/graphify python -m graphify outline skills/graphify/graphify/extract.py`,
  `python -m graphify callers NAME`, `python -m graphify affected NAME`. Do not use the graph as
  evidence when the task concerns the graph's correctness itself.
- New resolution behaviour needs a case in `tests/test_graphify.py`. Run `pytest` (or
  `uv run --no-project --with pytest python -m pytest`).

## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary (needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `GLOSSARY.md` + `docs/adr/`. See `docs/agents/domain.md`.
