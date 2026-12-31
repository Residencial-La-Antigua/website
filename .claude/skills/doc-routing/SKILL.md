---
name: doc-routing
description: Decide which doc file to update when documenting a change in this repo (README.md, DEVELOPMENT.md, DEPLOYMENT.md), by audience. Use when adding or updating project documentation.
---

| File             | Audience          | Contents                                                                                                                           |
| ---------------- | ----------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `README.md`      | Anyone            | Mission, feature-module overview, current progress, and a pointer to where feature work is tracked.                                |
| `DEVELOPMENT.md` | Contributors      | Local setup (Docker/`uv`), migrations workflow, creating a superuser, code formatting (Ruff/Prettier), production-readiness TODOs. |
| `DEPLOYMENT.md`  | Deployers         | Env vars, dev-vs-prod DB, Gunicorn concurrency, deploying on Railway                                                               |

When deciding where to add or update documentation, use the audience column
to pick the right file.
