---
title: "Hard Invariants vs. Personal Taste"
status: active
---

# Hard Invariants vs. Personal Taste — {{PROJECT_TITLE}}

Explicitly separating manufacturing, dimensional, or print constraints from personal taste prevents accidental tolerance regressions while keeping visual iteration fast. See [index.md](index.md) and [decisions.md](decisions.md) for governing context.

## Hard Technical, Dimensional & BOM Invariants

These parameters **must not change** without explicit verification and a recorded `D-XX` decision in [decisions.md](decisions.md):

| Parameter / Part | Specification | Tolerance / Rule | Verification Method |
| --- | --- | --- | --- |
| Coordinate Units | Primary unit (`mm` or `in`) | Never mix unit systems silently | CAD / export header check |
| Critical Mating / Clearance | Key mating dimensions | Document exact clearance tolerance | Caliper / interference check |
| BOM / Material Spec | Vendor part number / stock | Revision locked to proof export | BOM diff vs. schematic/model |

## Optional Personal Taste & Aesthetic Preferences

Flexible defaults that may be iterated freely provided every Hard Invariant above remains intact:

- Surface finish, non-structural fillets/chamfers, secondary colorways, typography, and presentation layout.

## Proof QA Pre-Export Checklist

- [ ] Units, scale, and datum origin verified on source file and exported proof
- [ ] Clearance / interference / DRC / print bleed and safe-margin checks pass
- [ ] BOM part numbers and quantities match current model revision
- [ ] Heavy generated exports (`*.stl`, `*.step`, scratch renders) remain excluded from git
