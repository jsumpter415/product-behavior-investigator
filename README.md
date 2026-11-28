# Product Behavior Investigator

An Antigravity plugin for high-rigor root-cause investigation of user-visible product failures. Ships a primary investigator agent, two read-only specialist subagents (`trace-correlator` and `client-state-tracer`), deterministic forensic helper scripts, and a 5-tier blind evaluation harness.

## Bundle Contents

- **Agents (`agents/`)**:
  - `product-behavior-investigator` — Primary investigator & orchestrator (`mainAgent` + `subagent`)
  - `trace-correlator` — Read-only specialist for HTTP/edge/API/queue ordering and rollout-cohort joins
  - `client-state-tracer` — Read-only specialist for cache hydration, async races, and first-committed-frame bugs
- **Skill (`skills/product-behavior-investigator/`)**:
  - Universal product-agnostic investigation protocol (`SKILL.md`) with a six-heading Evidence Report (`Verdict`, `Root Cause`, `Changes`, `Validation`, `Casualties`, `Next Step`)
  - `references/complex-investigations.md` — Multi-boundary and rollout-cohort protocol
  - `references/product-profiles.md` — Optional product-specific invariants (including the full Merosa profile)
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
- **Antigravity Evaluation**: `scripts/evaluate.py` fingerprints `SKILL.md`, `references/complex-investigations.md`, and the bundled `.md` agent definitions so Antigravity revisions track their own independent ledger cleanly. Evaluator references (`evaluation.md`, `cases.json`, `baseline.json`) stay strictly out of any blind candidate's context.
