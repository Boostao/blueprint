---
title: "Deployment Runbook"
status: active
# Optional: narrow covers globs for deployment contract files:
# covers:
#   - "Dockerfile*"
#   - "helm/**"
#   - "Caddyfile"
---

# Deployment Runbook — {{PROJECT_TITLE}}

Deployment specification covering containerized APIs and services (R Plumber, Python FastAPI/Uvicorn, Go HTTP, or Caddy reverse proxies). Return to [index.md](index.md) or [playbook.md](playbook.md) for local setup.

## Runtime & Container Build

- **Base image pinning:** Always pin explicit image versions or digests in `Dockerfile` (avoid `:latest`).
- **Local container build:**
  ```bash
  docker build -t {{PROJECT_NAME}}:dev .
  ```

## Configuration & Secret Handling

- Never commit `.env`, TLS private keys (`*.key`, `*.pem`), or live kubeconfigs (blocked in core `scripts/check-okf.py`).
- Document every required environment variable in `.env.example` and inject live values via orchestrator secrets or vault tooling.

| Variable | Required | Purpose | Secret? |
| --- | --- | --- | --- |
| `PORT` | No | Listening HTTP port (e.g. `8080`) | No |

## Orchestration & Reverse Proxy

- Document Helm chart overrides, ingress / `Caddyfile` TLS routing, replica counts, resource limits, and persistent volumes before production rollout.

## Healthchecks & Rollback

- **Probes:** Verify `/healthz` and `/readyz` return HTTP `200` after rollout.
- **Rollback:** Retain the prior immutable image tag/digest (or run `helm rollback <release> <revision>`) and re-verify healthchecks immediately after rollback.
