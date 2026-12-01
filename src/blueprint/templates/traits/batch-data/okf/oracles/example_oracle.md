---
title: "Data Oracle & Fixture Contract"
status: active
---

# Data Oracle & Fixture Contract — {{PROJECT_TITLE}}

Use `okf/oracles/` to define verifiable input/output contracts so batch pipelines (R, Python, Julia, Quarto, or shell) can be tested deterministically against fixtures before touching production data. See [../index.md](../index.md) and [../playbook.md](../playbook.md) for runtime setup.

## Input Schema & Provenance

| Dataset / Table | Source / Format | Required Columns & Types | Null / Uniqueness Rules |
| --- | --- | --- | --- |
| Primary Input | CSV / Parquet / DB | `id` (string), `as_of` (date), `value` (numeric) | `id` + `as_of` unique; no null `id` |

## Output Oracle & Tolerances

- **Row-count invariant:** Document expected cardinality relationships (e.g. 1:1 join preservation, non-zero output).
- **Numerical tolerance:** State exact or relative tolerance (e.g. `abs(actual - expected) <= 1e-6`) and rounding conventions.
- **Idempotency:** Running the same batch twice for the same partition or date must produce identical outputs without duplicate rows.

## Deterministic Dry-Run Procedure

```bash
# Run the pipeline against bounded fixture inputs (Rscript, python3, julia, or quarto render)
```
