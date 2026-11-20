# Specs

Specs are **living documents in the repo**, not issues. `docs/specs/<capability>.md` is the authoritative statement of what the system currently does in that capability area; it evolves with the code.

## Lifecycle

- **Draft**: `/to-spec` output is written to `docs/specs/<name>.md` on a branch and opened as a PR titled `Spec: <name>` (label `ready-for-human`). Discussion happens in PR comments; the spec PR is the sign-off surface.
- **Ratified**: merging the spec PR makes it the current spec. `/to-tickets` then slices it into ticket issues as usual; tickets link the spec PR (`Spec: #<pr>`) at the top of the body.
- **Evolving**: when a merged ticket changes observable behavior, update the affected `docs/specs/` file in the same PR (or a follow-up spec PR for larger changes). The spec file always describes the merged reality, not the aspiration.
- **Retired**: delete or mark a spec section `Deprecated` via PR; never rewrite history silently.

## Relationship to issues

GitHub issues remain the surface for **change proposals, tickets, triage, and discussion**. The spec file is the **ratified result**. Spec issue #78 and earlier spec issues stay as historical proposals; their settled content gets distilled into `docs/specs/` over time.

## Conventions

- One file per capability area (`docs/specs/supervision.md`, not per-ticket).
- Use the `/to-spec` template sections (Problem / Solution / User Stories / Implementation Decisions / Testing Decisions); drop sections once the capability matures and keep the behavioral contract.
- Keep `GLOSSARY.md` vocabulary; record durable rationale in `docs/adr/`, not in the spec.
