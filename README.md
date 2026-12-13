# Product Behavior Investigator

An Antigravity plugin for high-rigor root-cause investigation of user-visible product failures. Ships a primary investigator agent, two read-only specialist subagents (`trace-correlator` and `client-state-tracer`), deterministic forensic helper scripts, and a 5-tier blind evaluation harness.

## Bundle Contents

- **Agents (`agents/`)**:
  - `product-behavior-investigator` — Primary investigator & orchestrator (`mainAgent` + `subagent`)
  - `trace-correlator` — Read-only specialist for HTTP/edge/API/queue ordering and rollout-cohort joins
  - `client-state-tracer` — Read-only specialist for cache hydration, async races, and first-committed-frame bugs
- **Skill (`skills/product-behavior-investigator/`)**:
  - Universal product-agnostic investigation protocol (`SKILL.md`) with a six-heading Evidence Report (`Verdict`, `Root Cause`, `Changes`, `Validation`, `Casualties`, `Next Step`)
  - `references/audit-lessons.md` — Audit discriminating checks and mandatory third-run line-by-line coverage protocol
  - `references/complex-investigations.md` — Multi-boundary and rollout-cohort protocol
  - `references/pre-publish-audit.md` — Whole-product pre-publish audit protocol (remote sync, real-scale fixtures, truncation/fallback & UI checks)
  - `references/product-profiles.md` — Optional product-specific invariants (including the full Merosa profile)
  - `scripts/audit_coverage.py` — Programmatic file, line-range, binary, exclusion, and runtime-boundary coverage ledger & verdict enforcer
  - `scripts/checkout_snapshot.py` — Read-only Git branch, SHA, and dirty-file provenance helper
  - `scripts/correlate_traces.py` — Deterministic HAR/JSON/JSONL request-ID & revision joiner
  - `scripts/evaluate.py` + `references/cases.json` + `references/baseline.json` — 5-tier synthetic evaluation benchmark

## Validate & Install

```sh
agy plugin validate --strict ./product-behavior-investigator
agy plugin install ./product-behavior-investigator
```

After installation, select the **Product Behavior Investigator** agent or invoke `/product-behavior-investigator`.

## Pairing with CacheSurgeon (Cost, Speed & Secret Protection)

Multi-step investigations and 5-tier evaluation runs resend large code and trace contexts across many turns. Running Product Behavior Investigator through **[CacheSurgeon](https://github.com/jsumpter415/cachesurgeon)** (`OPENAI_BASE_URL=http://127.0.0.1:8787/v1` or `ANTHROPIC_BASE_URL=http://127.0.0.1:8787`) keeps prompt caches locked (40–87% lower token cost), automatically redacts `.env` secrets/PII from logs before cloud egress, and blocks accidental destructive tool calls at the proxy boundary.

## Evaluation Baseline

- **Codex Baseline**: `50/50` across Tiers 1–5 recorded in `references/baseline.json`.
- **Antigravity Evaluation**: `scripts/evaluate.py` fingerprints `SKILL.md`, `references/audit-lessons.md`, `references/complex-investigations.md`, `references/pre-publish-audit.md`, `references/product-profiles.md`, the bundled agent definitions, and the helper scripts (`audit_coverage.py`, `checkout_snapshot.py`, `correlate_traces.py`) so Antigravity revisions track their own independent ledger cleanly. Evaluator references (`evaluation.md`, `cases.json`, `baseline.json`) stay strictly out of any blind candidate's context.

### Tier 2000 development target

Full audits use a first-run runtime plan, evidence tied to the current in-scope file contents, and a third-run inventory rebuilt from the source. See [audit instructions](skills/product-behavior-investigator/references/audit-lessons.md). Earlier ledgers retain file coverage. Add the plan, rerun checks without current source hashes, and record the independent review before claiming PASS.

The verifier regression test covers 1,500 combinations of three plans, four reviews and five evidence states at each of three handoffs. The five-tier blind investigation benchmark remains a separate measure. Coverage depends on accurate inventory and truthful observations.
