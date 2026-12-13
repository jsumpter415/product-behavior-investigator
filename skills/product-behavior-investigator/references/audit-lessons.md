# Audit lessons

Use the product's claim to choose the check. Record the input, expected observation derived independently of the implementation, actual observation, and remaining limit.

| When the product claims… | What to check |
| --- | --- |
| A view or export preserves important events | Count rare events by type in a representative source and record their times and identities. Compare those values independently against the parsed result, rendered view and downloaded artifact. Include an event beyond the sample cap and check first-to-last time coverage. A matching digest can coexist with shared omissions. |
| Multiple input formats yield the same measurement | Check each format and one mixed input. Remove a required identity or unit conversion and verify the result becomes unknown where attribution or timing cannot be recovered. Check a small known distribution against the stated percentile convention. |
| A control freezes a display or makes evidence readable | Observe every value covered by the label before and after new data arrives, then resume. Inspect the densest portion of the real view at the supported narrow width, including labels near its edges. |
| An import or command rejects invalid input | In an isolated fixture, start with a known good artifact. Check the returned status, diagnostic and preserved artifact after invalid input. For a CLI, include a mistyped option. |
| A release, benchmark or soak establishes readiness | Compare the tested tree with the distributed revision, including untracked dependencies. Identify which workload, target, duration and measurement boundaries the evidence covers. Exercise the bundled sample through the documented entry point. |

For a retrospective, distinguish a defect demonstrated on the earlier revision, a claim the earlier review left untested, and a change introduced later. If the original evidence cannot distinguish them, record that uncertainty.

## Mandatory third run of a full-process audit

1. Use run one to map the whole requested process and run two to exercise it. In run three, independently inventory the evaluated revision and working-tree changes against that map. Include every entry point, alternate path, dependency owned by the project, configuration, test, and user-facing claim involved, even when the earlier runs passed. Record excluded paths and why.
2. Read every line of every in-scope text file in order, including unchanged sections. For each contiguous range record the path, first and last line, behavior or claim checked, and evidence or unresolved question. Carry the ledger forward across sessions. For binary artifacts record identity and the inspection performed. A search hit, diff, or passing test cannot establish coverage of surrounding lines.
3. Follow each handoff in both directions. Compare what the producer actually emits with what each consumer reads, persists, displays or exports. Check branches for failure, fallback, retry and partial completion where present. Compare documentation and tests with observed behavior. Log every discrepancy, including minor wording and measurement differences, with source location, expected and actual behavior, evidence status and impact. Keep investigating after the first finding.
4. Before closing, reconcile ledger ranges against actual file lengths and the inventory. Reopen gaps and ranges changed since inspection. Report files and lines reviewed versus in scope, exclusions, and runtime boundaries still unverified. If time, context or access runs out, return PARTIAL or BLOCKED with the next unread range. Claim completion only for the recorded scope.
