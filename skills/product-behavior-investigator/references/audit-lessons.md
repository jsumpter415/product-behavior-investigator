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
