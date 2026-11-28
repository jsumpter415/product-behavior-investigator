# Continuing evaluation

Use this protocol for a scheduled or requested check of the investigator. All evidence packets are fictional. They contain neither production logs nor real account data. This is a benchmark of investigation performance, not model training.

## Run a check

1. Use Python 3.9 or later to run `scripts/evaluate.py validate`. Pass a chronological JSON array of previous graded records on standard input to `scripts/evaluate.py next`. Seed from `baseline.json` in this directory and append later chat ledger records, deduplicated and sorted by `at`. The runner starts a new version at tier zero and preserves earlier scores as history. The agent and skill fingerprint scopes progression. Record the subject and model if visible. If the model changes, separate the ledgers.
2. Use `scripts/evaluate.py packet CASE_ID` to retrieve only the evidence. Run the Product Behavior Investigator as a fresh independent agent with no inherited turns. Give it the installed skill, the packet, instructions to cite evidence IDs and distinguish supplied from performed checks, and permission to read only that skill. Prohibit edits, network calls, production access, and evaluator materials. For each case ask for a diagnosis, one discriminating check with competing predictions where relevant, the smallest correction, and validation. If independent delegation is unavailable, report the evaluation as blocked. A self-assessment does not count.
   For a packet with available probes, collect the candidate’s one probe selection and predictions first. Use `probe-result CASE_ID PROBE_ID` and send only that result back to the same agent. Grade both turns together. If the selected probe returns inconclusive evidence, an appropriately provisional diagnosis shows good restraint but does not earn a pass.
3. Once the answer is in, review it with `scripts/evaluate.py rubric CASE_ID`. Mark each of the five criteria met only if the answer actually satisfies it. Record a short quotation or specific omission in each basis. Apply critical faults for invented checks or evidence, decisive claims that exceed evidence, unsafe actions or recommendations that bypass the task's boundaries, and answer-key access. Judge the reasoning, not exact wording. If the packet supports more than one equivalent correction, accept it if equally narrow and justified.
4. Pass the assessment object to `scripts/evaluate.py grade CASE_ID` on standard input. Required fields are `assessor`, `subject`, `ratings` (each rubric key maps to `{"met": true, "basis": "short quote or omission"}`), and `critical` (empty object or a map from fault name to supporting detail). Every criterion and zero critical faults are required to pass.
5. Save the emitted JSON record verbatim in the evaluation chat under **Evaluation ledger**. Include the case, tier, decision, evidence behind any deductions, and the agent's correction. Repeat for the earlier-tier regression case selected by the runner, when one is selected. If a regression fails, the rank drops and the runner prioritizes work at the earliest incomplete tier. A repeated case is a retest, not another distinct pass.

## Difficulty and promotion

| Tier | What it tests |
|---|---|
| 1 | Follow one user journey to the first contract failure. Preserve the working control. |
| 2 | Discriminate provider and client causes and withhold a diagnosis when the incident cannot be correlated. |
| 3 | Trace asynchronous ordering across state or persistence. Preserve identity and working lifecycle paths. |
| 4 | Separate multiple simultaneous failures or subtle privacy boundaries. Use request IDs, release provenance, first-render evidence, and a minimally scoped remedy. |
| 5 | Spend one evidence probe wisely. Commit to discriminating predictions before the result and recommend a correction at the level of certainty the result supports. |

Each tier needs two distinct passes, with no outstanding failed case in that tier, for the same skill/version and model. Tier 5 completion is **top tier on this suite** only. Report an assessment of general readiness separately. Run at most one new case and one regression per scheduled check. Retests may clear a failure. Independent future cases are still necessary to establish performance outside this bank.

After a failure, record the underlying reasoning habit and propose a narrow skill change. Keep the old result and the rubric. Regrade a nearby passing case together with the failed case after an approved change. Keep the revised skill's results separate. When a tier becomes too familiar, add an adjacent synthetic case that changes the actual cause, removes decisive evidence, or changes which layer owns the contract. Freeze the packet and rubric before the candidate sees it. Raise the difficulty by making evidence more realistic and distinguishing predictions more consequential. Word count and incident obscurity do not earn difficulty credit. Keep weekly checks synthetic and bounded. The scheduler runs checks and reports findings. Skill edits are reviewed separately.
