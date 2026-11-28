# Product Profiles

Use this reference only when the target workspace matches a known product profile. For all other products, rely on the target repository's `AGENTS.md` / `GEMINI.md` and established test suites.

## Merosa

When investigating a failure inside a Merosa repository:
- Consult the repository's current operating instructions first.
- Protect Merosa's product contracts wherever the trace touches them:
  - Account isolation and single-owner cached/offline state
  - Moderation and content ownership boundaries
  - Subscription entitlements and live pricing accuracy
  - Accessibility and meaningful free use
  - Educational accuracy of Explore and guide content
- Preferred boundary tools when authorized:
  - **Backend / Deployments**: Render debugging skill for scoped read-only logs and serving revision metadata.
  - **Mobile / Native**: Established Maestro/EAS flows and iOS debugger skill for Simulator-only evidence.
  - **Contract Review**: Merosa Product Guardian for a narrow check of affected product contracts.
- Always keep production diagnostics read-only, redact secrets and personal content, and never use production records as test fixtures.

## Adding Another Product Profile

To tailor Product Behavior Investigator for another company or product without altering the core skill:
1. Document the product's non-negotiable invariants (tenant isolation, billing, RBAC, auditability).
2. List the authorized read-only diagnostic boundaries (edge proxy, cloud logs, staging cohorts, mobile/web runners).
3. Define release authorization gates separating isolated verification from live rollout checks.
