# CLAUDE.md

## Naming convention

Code (models, field names, variables, etc.) is in **English**.
`verbose_name`/`verbose_name_plural` on models, and admin-facing labels, are
in **Spanish**. URL paths (`calendario/urls.py`) are also in Spanish, since
they're user-facing.

## Verify UI changes by actually driving the browser

The `run-website` skill (`.claude/skills/run-website/`) wraps a Playwright
driver for actually clicking through rendered pages. For frontend changes,
drive the real page via the `run-website` skill and look at the resulting
screenshot.

When testing, create disposable test fixtures for the interaction and clean
them up afterward. Never modify or delete the user's actual data (their real
events, confirmations, `is_active`/`is_staff` flags, etc.) as a side effect of
verification.

## Workflow

Work is broken into small, single-purpose commits with a consistent informal taxonomy. Prefixes like Feature:, Bugfix:, Style:, DB:, Doc: are used consistently to say what kind of change a commit is, even without a formal conventional-commits setup.

Epics are decomposed into numbered user stories, not necessarily implemented in numeric order - stories are sequenced by actual dependency order during planning, not by their original numbering in the epic doc. Related fixes and small polish commits get their own dedicated commits right next to the story that needed them, rather than being folded in. Separate documentation commits follow the completion of an epic.

All the granular, story-by-story work stays on the feature branch and only collapses to one commit at merge time. The main branch reads as a changelog of features/fixes, not a play-by-play.

## Git hygiene

- Before any destructive git operation, check `git status` first.
- Before force-pushing, verify with `git diff origin/<branch> <branch>
--stat` and `git merge-base` — use `--force-with-lease`, never a raw
  `--force`.

## Agent skills

### Issue tracker

Issues and specs live as GitHub issues in `Residencial-La-Antigua/website`, managed via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default canonical labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

See `docs/agents/domain.md`.
