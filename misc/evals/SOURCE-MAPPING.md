# Eval Framework v2 — Source Mapping & Best-Practice Validation

**Phase:** 4.5
**Date:** 2026-06-03
**Status:** Mapping complete; of the gaps, the 5 P0 items and P3-2 are built, and the other items are open

## Purpose

Map each eval layer (Phases 1–4) to the research sources it draws from, deep-dive our implementation against those sources, and document gaps with priority.

---

## Layer-to-Source Matrix

| Layer | Primary Sources | Secondary Sources |
|-------|----------------|-------------------|
| **Phase 1 (Process)** | tau-bench (fault classification), MINT (per-turn marginal gain), Promptfoo (trajectory assertions) | DeepEval (tool correctness), Inspect AI (solver/scorer separation) |
| **Phase 2 (Artifact)** | Conftest/OPA (policy-as-code), SWE-bench (binary pass/fail), WebArena (environment state) | AgentBench (multi-env scoring), Terratest (apply/destroy) |
| **Phase 3 (Knowledge)** | Agent-as-a-Judge (hierarchical requirements) | DeepEval (faithfulness), Promptfoo (contains/regex) |
| **Phase 4 (Regression)** | tau-bench (pass^k), Braintrust (snapshots + CI gates) | Langfuse (versioned baselines), Phoenix (experiment tracking) |

---

## Phase 1 — Process Assertions

### Source Alignment

| Source | Alignment | Gap |
|--------|-----------|-----|
| tau-bench | Strong — failure taxonomy covers 4/5 modes | Missing `premature_termination` class |
| MINT | Partial — `tool-effectiveness` uses output-diff heuristic, not goal-state advancement | Could add optional `progress_indicators` |
| Promptfoo | Strong — superset of their trajectory types | No standalone `tool-args-match` (ours is nested under `tool-called`) |
| DeepEval | Partial — `tool-args-schema` checks calls of `tool` against `schema` (jsonschema), with one pass or fail per assertion, not per-call scoring | No per-call score |
| Inspect AI | Strong — Trajectory dataclass is clean contract boundary | No gap |

### Gaps to Close

| # | Gap | Effort | Priority | Rationale |
|---|-----|--------|----------|-----------|
| P1-1 | `tool-args-schema` assertion type: checks calls of `tool` against `schema` (jsonschema; `_eval_tool_args_schema`, process_assertions.py) (done) | n/a | **P0** | Narrows the DeepEval granularity gap (one pass or fail per assertion, no per-call score); catches arg regressions without LLM |
| P1-2 | Add `progress_indicators` optional field to `tool-effectiveness` | ~15 LOC | **P1** | Partial MINT semantics; regex patterns in tool results that count as progress |
| P1-3 | Add `premature_termination` failure class when step-count < min and no final output (a step count below min already fails as `insufficient_steps`, process_assertions.py; the no-final-output half is open) | ~5 LOC | **P1** | Closes tau-bench coverage gap |

### What We Do Well

- `no-tool-called` (negative assertion) has no Promptfoo/DeepEval equivalent
- Failure taxonomy with `failure_class` enables triage — DeepEval only gives scores
- Elicitation/scorer separation matches Inspect AI without requiring base class adapters
- Subprocess-based elicitation means any CLI tool can be the subject

---

## Phase 2 — Artifact Validation

### Source Alignment

| Source | Alignment | Gap |
|--------|-----------|-----|
| Conftest/OPA | Low — `hcl-attribute-check` can parse HCL with python-hcl2, but no repo file or CI job installs it, so its regex fallback is what runs, and no evals.json uses the assertion yet; `hcl-resource-exists` is regex-based | Attribute checks run on regex (the leaf attribute name only); no parsed YAML queries (only `yaml-valid`) |
| SWE-bench | Partial — static analysis only, no `terraform plan` | Plan-level semantic errors missed |
| Terratest | Conscious gap — no apply/destroy (cost, credentials, speed) | Correct scope decision |
| AgentBench | N/A — text file artifacts don't need multi-env scoring | Skip-on-missing handles portability |
| WebArena | Minimal — our "environment state" IS the file tree | Correct for IaC artifacts |

### Gaps to Close

| # | Gap | Effort | Priority | Rationale |
|---|-----|--------|----------|-----------|
| P2-1 | `hcl-attribute-check` assertion: parses HCL with python-hcl2 and queries attributes, with a regex fallback when python-hcl2 is missing (`_eval_hcl_attribute_check`, artifact_validation.py) (done in code; no repo file or CI job installs python-hcl2, so the regex fallback is what runs, and no evals.json uses the assertion yet) | n/a | **P0** | Narrows the Conftest gap (regex fallback without python-hcl2, no parsed YAML queries); enables "an eks_cluster has encryption" checks (passes when any matching block has the attribute; `resource_name` pins one block) |
| P2-2 | Add `terraform-plan` validator (mock providers, no apply) | ~40 LOC | **P1** | Catches semantic errors `validate` misses (invalid refs, circular deps) |
| P2-3 | Add Conftest as optional validator type | ~30 LOC | **P2** | For teams that already have Rego policies |
| P2-4 | Add `kustomize build` validator for K8s | ~20 LOC | **P2** | Closer to "final state" than raw YAML parse |

### What We Do Well

- Graceful skip-on-missing pattern (tool not on PATH → status=skipped, not failure)
- Plugin-style `_STRUCTURAL_EVALUATORS` registry makes adding new types trivial
- Binary pass/fail with failure taxonomy matches SWE-bench scoring model
- No apply/destroy is correct — keeps evals fast, cheap, repeatable

---

## Phase 3 — Knowledge Assertions

### Source Alignment

| Source | Alignment | Gap |
|--------|-----------|-----|
| Agent-as-a-Judge | Strong — `group`, `weight` and `when_parent_matches` are in the runner (knowledge_assertions.py), and check_hygiene.py validates group entries with the runner's `validate_assertion` | None for the designed fields; groups are one level only (a child cannot be a group) |
| DeepEval | Divergent approach — we use mandatory `source` annotation vs their LLM entailment | Our approach is deterministic and auditable; their approach catches semantic equivalence |
| Promptfoo | Strong — our types cover contains/regex/not-contains | Missing: a knowledge-layer script assertion type (the artifact layer has a `script` validator, `_validator_script` in artifact_validation.py) |

### Gaps to Close

| # | Gap | Effort | Priority | Rationale |
|---|-----|--------|----------|-----------|
| P3-1 | Hierarchical assertions (`group`, `weight`, `when_parent_matches`; `_evaluate_group`, knowledge_assertions.py), validated by check_hygiene.py (done) | n/a | **P0** | Closes the largest design-implementation gap; suites can use groups (none does yet) |
| P3-2 | Per-assertion `weight` field, also without groups (`_evaluate_flat` sets it, and the pass rate is weighted; knowledge_assertions.py) (done) | n/a | **P1** | Weights the per-run pass rate, since some assertions matter more; the composite and regression scores ignore weights |
| P3-3 | Add a knowledge-layer `script` assertion type (run arbitrary command, exit code = pass/fail); the artifact layer already has a `script` validator | ~25 LOC | **P2** | Closes Promptfoo `javascript` gap; enables structural checks without new types |
| P3-4 | Consider `must-contain-semantic` (embedding similarity) | ~80 LOC + dep | **P3** | Bridges DeepEval gap; catches paraphrases that regex misses |

### What We Do Well

- Mandatory `source` field creates auditable chain — zero-hallucination alternative to LLM faithfulness checks
- `must-contain-one-of` has no Promptfoo equivalent (useful OR-group)
- Schema validation before eval catches malformed assertions early

---

## Phase 4 — Regression + Snapshots

### Source Alignment

| Source | Alignment | Gap |
|--------|-----------|-----|
| tau-bench | Strong — pass^k implemented correctly, K configurable (`regression.pass_k` in `.skilleval.yaml`), though the merge gate accepts only K = 3 | No explicit flake_rate = pass^1 - pass^k metric |
| Braintrust | Partial — baseline exists but single-file; it records the eval-set content hash (`eval_set_hash`, of evals.json only) | Overwrites baseline; a changed evals.json only warns on a baseline compare, not under `--gate` and not when either hash is missing |
| Langfuse | Partial — git SHA recorded, and regressed layers drill down per eval case | On a baseline compare, per-case drill-down covers the knowledge, process and artifact layers, and not `--from-history` runs; `--gate` reports every task-result case |
| Phoenix | Weak — stddev stored but unused for significance | No significance test; run_all_evals.py and run_task_evals.py append to history/<skill>.jsonl (last 50 kept), and run_all_evals.py reads it for a delta against the previous run, a last-5 table and `--fail-on-regression`; no trend statistic is computed |

### Gaps to Close

| # | Gap | Effort | Priority | Rationale |
|---|-----|--------|----------|-----------|
| P4-1 | Eval-set content hash in the baseline schema (`compute_eval_set_hash`, snapshot.py); regression.py warns when it changes on a baseline compare (done) | n/a | **P0** | Flags a changed evals.json between runs on a baseline compare; triggering.json and fixtures are not hashed, and `--gate` does not check it |
| P4-2 | Per-eval-case delta in the regression report for regressed layers (`compute_case_deltas`, regression.py) (done) | n/a | **P0** | Enables tracing regression to specific eval/assertion |
| P4-3 | Statistical significance gate (z-test using stored stddev) | ~30 LOC | **P1** | Avoids false alarms on small N; uses already-captured stddev |
| P4-4 | Timestamped baseline history (baselines/<timestamp>.json) | ~20 LOC | **P1** | Braintrust immutability; enables trend analysis |

### What We Do Well

- pass^k as CI gate dimension matches tau-bench exactly
- Configurable threshold per skill
- Structured baseline schema with git SHA + model metadata
- WARNING vs REGRESSION exit code distinction (borderline handling)

---

## Phase 5 Design Validation

The Phase 5 design (`.skilleval.yaml` + composite scoring + letter grades) maps to:

| Feature | Source Pattern | Alignment |
|---------|---------------|-----------|
| Composite score with weights | Braintrust composable Score(0-1) | Strong |
| Per-skill weight redistribution | DeepEval configurable metrics | Strong |
| Letter grades | No direct source — our addition | N/A |
| Config traversal | Promptfoo per-project config | Strong |
| Eval-set pinning | Braintrust dataset pinning | Partial: the baseline records the hash of evals.json only, and a change only warns on a baseline compare, not under `--gate` (see P4-1) |

Phase 5 design is sound. `.skilleval.yaml` takes an `eval_set_hash` field (skilleval_config.py), but no code reads it after loading: the regression engine's baseline compare checks the baseline's hash instead (P4-1).

---

## Consolidated Priority List

### P0 — Must-do (listed before Phase 5, which is now built)

| ID | Layer | Change |
|----|-------|--------|
| P3-1 | Knowledge | group/weight/when_parent_matches hierarchy (done) |
| P2-1 | Artifact | `hcl-attribute-check`, parsed HCL with a regex fallback (done in code; nothing in the repo installs python-hcl2, so the regex fallback runs) |
| P4-1 | Regression | eval-set content hash in the baseline schema (done) |
| P4-2 | Regression | per-eval-case delta in the regression report (done) |
| P1-1 | Process | `tool-args-schema` assertion type (done) |

### P1 — Should-do (listed before Phase 5, which is now built)

| ID | Layer | Change |
|----|-------|--------|
| P1-2 | Process | `progress_indicators` on tool-effectiveness |
| P1-3 | Process | `premature_termination` failure class |
| P2-2 | Artifact | `terraform-plan` validator |
| P3-2 | Knowledge | Per-assertion `weight` field (done) |
| P4-3 | Regression | Statistical significance gate |
| P4-4 | Regression | Timestamped baseline history |

### P2 — Nice-to-have (not built)

| ID | Layer | Change |
|----|-------|--------|
| P2-3 | Artifact | Conftest as optional validator |
| P2-4 | Artifact | `kustomize build` validator |
| P3-3 | Knowledge | `script` assertion type (the artifact layer already has a `script` validator) |
| P3-4 | Knowledge | `must-contain-semantic` (embeddings) |

---

## Conclusion

The implementation is well-aligned with source patterns across all 4 layers. The 5 P0 items are built, **P3-1** (hierarchical assertions) included: it is in the runner, and check_hygiene.py validates group entries. Of the other items only P3-2 is built; the rest are open.
