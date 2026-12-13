# Pre-Publish & Cross-Boundary Product Audit Protocol

Use this workflow when auditing a project before pushing a public repository, publishing a release, or submitting a hackathon/Devpost entry (or whenever verifying whole-product integrity rather than a single isolated patch).

## 1. Whole-Product Scope (No Patch-Only Tunnel Vision)
- Trace the entire producer-to-consumer pipeline end to end: native/backend producer → ingestion/parser/API server → CLI/proof export → browser/UI client → launch scripts and documentation (`README.md`, submission docs).
- Never limit an audit to `changes.patch` or recently touched hunks. Pre-existing bugs in untouched functions, UI canvases, or docs still break the published product.

## 2. Provenance & Remote Sync Check
- Run `scripts/checkout_snapshot.py` against the target repository before reading or evaluating code.
- Inspect `is_dirty`, `dirty_counts`, `upstream`, `ahead`, `behind`, and `publish_sync_warnings`. Flag uncommitted tracked/untracked work, unpushed local commits (`ahead > 0`), or missing upstream branches as publication blockers when judging public-repo parity.
- Cross-check claims, metrics, file paths, button/label names, and CLI commands in `README.md`, launch scripts, and submission documents against the live code and shipped fixtures.

## 3. Real-Scale Artifact Execution (Anti-Toy-Fixture Rule)
- Read-only investigation explicitly **permits and requires** non-mutating runtime verification (running existing test suites, invoking parsers/CLIs/analyzers in read-only or isolated mode, and inspecting rendered outputs). Do not confuse "read-only" with "read files without running anything."
- Never rely solely on small synthetic unit fixtures (e.g., 20-line samples) when real-scale captures, logs, or production-sized artifacts exist in the workspace. Run the pipeline on the **largest real captures/fixtures** available.
- For every real-artifact output, inspect:
  - Timeline/window coverage (`outputSpan / fullCaptureSpan`): verify it does not silently truncate early.
  - Summary vs. detail parity (e.g., `ipcSamples` vs. `ipcGraph` edge counts, CLI vs. API JSON/Markdown).
  - Unexpected `null`, `"N/A"`, `"system"`, or generic fallback IDs (`proc:<pid>`, `unknown`) that indicate missing attribution or broken field extraction on real inputs.

## 4. Bounded-Output, Truncation & Silent-Fallback Audit
- Search the codebase for every hard cap or truncation (`.slice(`, `.splice(`, `limit`, `max`, `topN`) and verify whether high-signal incident/fault/error records can be crowded out by routine volume. Require priority retention and explicit omission counts when caps are exceeded.
- Inspect every silent fallback (`?? default`, `|| fallback`, `if (modeFlag) skipOtherSource`) and ensure:
  - Missing required metadata (such as clock scale on cycle timestamps) produces an explicit insufficient-evidence/error state rather than a silent passing default.
  - Presence of one telemetry source never silently drops SLA breaches or errors in another active source.

## 5. Downstream-Reader Trace on Narrowed Contracts
- Whenever a function reassigns, filters, or narrows a state/snapshot/payload object (for example replacing `snapshot` with a reduced object in trace mode), inspect **every subsequent read** of that variable and its derived fields in the same module and callers to confirm critical fields (such as recovery timings or identifiers) were not unintentionally discarded.

## 6. Negative-Input & Atomicity Probes
- Exercise negative and boundary inputs safely (in tests or an isolated copy):
  - Malformed numeric/string tokens (`NaN`, non-finite values, missing units) — ensure strict parsing rejects them as `null`/error rather than leaking `NaN` past `!== null` checks.
  - Invalid/corrupt binary or file uploads — verify validation happens before mutating or overwriting persistent files on disk, and failures return non-`2xx` HTTP status codes.
  - Unknown CLI flags and invalid boolean/enum API fields — verify explicit failure or accurate error messages rather than silent default fallbacks or misleading templates.

## 7. Interactive UI & Visual State Invariants
- Verify initial boot-state coherence across panels so default loaded fixtures do not contradict live status indicators without explanation.
- Verify **Freeze / Pause** controls lock all derived readouts, annunciators, badges, and live logs—not just the primary canvas—while live streams continue arriving.
- Inspect rendered desktop (`1440×900`) and mobile (`375×812`) viewports for above-the-fold clipping of primary actions (`overflow: hidden`), canvas/chart marker and graph label collisions, accessible form labels, and stale UI copy.

## 8. Anti-Rubber-Stamp Verdict Rule
- **Never emit `Verdict: PASS` from static source or diff reading alone.**
- If real-scale fixtures, runtime execution, negative-input probes, or rendered UI boundaries were not executed in that pass, the verdict **must** be `PARTIAL` or `BLOCKED`, and every unexecuted boundary must be named explicitly under **Casualties**.
- Enforce full-process coverage and 3-run runtime boundary reconciliation programmatically via `scripts/audit_coverage.py verify --ledger <path> --claimed-verdict <VERDICT> --require-runtime`. Reconcile the Run 1 runtime boundary inventory (`plan-runtime`) against Run 2 execution evidence (`record-runtime`) and the Run 3 independently reconstructed boundary list (`review-runtime`). `PASS` is blocked whenever any in-scope file, line range, or binary artifact is unaccounted for or stale, or whenever any required runtime boundary is missing, unverified, stale, waived with `not_applicable`, newly discovered without execution evidence, or excluded without explicit justification (`exclude` / `exclude-runtime`).
