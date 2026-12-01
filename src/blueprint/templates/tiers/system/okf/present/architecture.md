---
title: "Architecture"
status: active
# Optional: add narrow public-contract globs (avoid blanket "src/**"):
# covers:
#   - "pyproject.toml"
#   - "openapi.yaml"
---

# Architecture — {{PROJECT_TITLE}}

## Component Topology

<!-- Replace with actual subsystems, source paths, and public interface contracts -->

| Component | Path | Responsibility | Interface / Contract |
| --- | --- | --- | --- |
| Core application | `src/` | Primary runtime modules and entrypoints | Public API / CLI / IPC contract |

## Interfaces & Data Flow

Summarize how inputs enter the system, how state is validated and stored, and where external integration boundaries sit.

## Security & Runtime Boundaries

- Document authentication, authorization, network boundaries, and secret injection.
- See [domain.md](domain.md) for domain invariants, [../decisions.md](../decisions.md) for architectural rationale, and [../playbook.md](../playbook.md) for verification commands.
