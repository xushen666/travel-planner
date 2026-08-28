# Travel Agent

面向旅行场景的 langchain + RAG 工程化项目（智能旅行知识问答 + 行程规划生成）。

## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature-slug>/` (spec + numbered ticket files). See `docs/agents/issue-tracker.md`.

### Triage labels

Five canonical roles with default label strings (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout: `CONTEXT.md` at the repo root + `docs/adr/` for decisions. See `docs/agents/domain.md`.
