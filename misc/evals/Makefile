# misc/evals/Makefile — drives skill-creator eval machinery for all maintained skills.
#
# All module-mode scripts require cwd = misc/evals/scripts/skill_creator/ (scripts/ is a Python
# package with an empty __init__.py, so `python3 -m scripts.<name>` is mandatory), except
# report-% (orphaned), which runs from skills/skill-creator/.
# Recipes `cd` into that directory before invoking Python, and pass eval-set / output
# paths as absolute paths ($(EVALS_ROOT)/…) so the cwd change is invisible to callers.
#
# Override on the command line:
#   make triggering-eks-recon MODEL=claude-opus-4-6-v1
#   make benchmark-eks-recon BENCHMARK_DIR=/abs/path/to/run-dir
#
# MODEL default is the current Claude flagship. The `claude` CLI has no cheap
# availability probe (`--help` accepts any --model string, including bogus
# ones), so we don't try to auto-detect — override if your env exposes a
# different alias.

SHELL          := /bin/bash

EVALS_ROOT     := $(CURDIR)
REPO_ROOT      := $(abspath $(CURDIR)/../..)
SKILLS         := $(shell find $(EVALS_ROOT) -maxdepth 1 -mindepth 1 -type d ! -name 'workspace' ! -name '_template' ! -name 'scripts' ! -name 'history' ! -name 'setup' ! -name '.*' -printf '%f\n' | sort)
SC_DIR         := $(REPO_ROOT)/skills/skill-creator
SC_COPY        := $(EVALS_ROOT)/scripts/skill_creator

# ---------- model / provider configuration ------------------------------------
# PROVIDER selects how `claude -p` reaches a model:
#   bedrock    (default) — sets CLAUDE_CODE_USE_BEDROCK=1 and uses a Bedrock
#                          inference-profile ID. Required on AWS-only setups.
# Override per invocation: `make triggering-all MODEL=<Bedrock model or inference-profile ID>`.
# Defaults for MODEL are provider-aware; explicit MODEL= always wins.
PROVIDER       ?= bedrock

ifeq ($(PROVIDER),bedrock)
  MODEL        ?= global.anthropic.claude-opus-4-6-v1
  export CLAUDE_CODE_USE_BEDROCK := 1
else
  $(error PROVIDER must be 'bedrock', got '$(PROVIDER)')
endif

NUM_WORKERS    ?= 10
RUNS_PER_QUERY ?= 3
THRESHOLD      ?= 5

# Per-skill default locations (override with WORKSPACE=… / BENCHMARK_DIR=…)
workspace_dir   = $(EVALS_ROOT)/$(1)/workspace
benchmark_dir   = $(EVALS_ROOT)/$(1)/workspace
triggering_json = $(EVALS_ROOT)/$(1)/triggering.json
evals_json      = $(EVALS_ROOT)/$(1)/evals.json

VALIDATE_T   := $(addprefix validate-,$(SKILLS))
TRIGGERING_T := $(addprefix triggering-,$(SKILLS))
BENCHMARK_T  := $(addprefix benchmark-,$(SKILLS))
REPORT_T     := $(addprefix report-,$(SKILLS))
PACKAGE_T    := $(addprefix package-,$(SKILLS))
REVIEW_T     := $(addprefix review-,$(SKILLS))
TASK_T       := $(addprefix task-,$(SKILLS))

# Task-axis defaults (PLAN §2). RUNS_PER_PROMPT empty (the default) runs each
# case the skill's regression.pass_k times (.skilleval.yaml, 3 when unset);
# set it to override. INCLUDE_LIVE_ONLY=1 enables prompts that require a real
# cluster (eks-recon, eks-operation-review). KUBECONFIG_RO feeds the sandbox a
# read-only kubeconfig; the only AWS credentials handed to the subject are the
# eval-role session.
RUNS_PER_PROMPT   ?=
INCLUDE_LIVE_ONLY ?= 0
READONLY_SECRETS  := $(EVALS_ROOT)/.secrets
KUBECONFIG_RO     ?= $(READONLY_SECRETS)/kubeconfig.readonly
TASK_RUNS          = $(if $(strip $(RUNS_PER_PROMPT)),--runs $(RUNS_PER_PROMPT))
TASK_LIVE          = $(if $(filter 1,$(INCLUDE_LIVE_ONLY)),--include-live-only $(if $(wildcard $(KUBECONFIG_RO)),--kubeconfig $(KUBECONFIG_RO)))

# Gate defaults (gate, gate-all, gate-changed; HARNESS, SUBJECT_MODEL and
# BASE_REF also task-<skill> and triggering-<skill>). HARNESS is
# the subject: claude, kiro or codex. SUBJECT_MODEL is the subject's model;
# empty uses the runners' per-harness default (MODEL on claude,
# run_triggering.HARNESS_SUBJECT_MODELS on codex and kiro); the grader stays
# claude -p on MODEL. BASE_REF is the git ref the old arm takes the skill
# from; empty uses the runner's default (`v1.3.0`); gate-changed sets it to
# BASE, so a changed skill is compared with its previous version; a skill
# absent there runs its task cases against without_skill and its trigger
# queries on with_skill alone (triggering has no without_skill arm).
# BASE_REF=none fails gate on a run
# key with a trigger case: regression.py --gate needs the triggering base arm.
HARNESS           ?= claude
SUBJECT_MODEL     ?=
SUBJECT_ARG        = $(if $(strip $(SUBJECT_MODEL)),--subject-model $(SUBJECT_MODEL))
BASE_REF          ?=
TASK_BASE          = $(if $(strip $(BASE_REF)),--base-ref $(BASE_REF))
# The deterministic stages the gate runs before any eval: one shell command
# list, run in order (class admission checks, schema validation, link check,
# size check); the first that exits non-zero stops the gate before any model
# call. Empty here: the changes that own those checks set it.
GATE_STAGES       ?=
# SKILL reaches recipe shells as text, so a target that takes it checks the
# shell's value first. This is no guard against make itself: a $(shell ...) or
# other make function inside SKILL runs while make expands the recipe, before
# this check (even under make -n); evals.yml checks the dispatched name before make.
skill_ok = @[[ "$$SKILL" =~ ^[A-Za-z0-9_.-]+$$ ]] || { echo "SKILL must match [A-Za-z0-9_.-]+"; exit 1; }

PROCESS_T    := $(addprefix process-,$(SKILLS))
ARTIFACT_T   := $(addprefix artifact-,$(SKILLS))
KNOWLEDGE_T  := $(addprefix knowledge-,$(SKILLS))
SNAPSHOT_T   := $(addprefix snapshot-,$(SKILLS))
REGRESSION_T := $(addprefix regression-,$(SKILLS))
COMPOSITE_T  := $(addprefix composite-,$(SKILLS))

.PHONY: help list-skills validate-all triggering-all task-all task-all-parallel \
        init-evals init-evals-finalize check-evals-coverage hygiene \
        process-all artifact-all knowledge-all composite-all \
        gate gate-all gate-changed gate-stages eval-manifest \
        $(VALIDATE_T) $(TRIGGERING_T) \
        $(BENCHMARK_T) $(REPORT_T) $(PACKAGE_T) $(REVIEW_T) $(TASK_T) $(PROCESS_T) $(ARTIFACT_T) $(KNOWLEDGE_T) $(COMPOSITE_T)

help:
	@echo "Per-skill targets (SKILL in: $(SKILLS)):"
	@echo "  validate-<skill>    A  quick_validate.py          (deterministic)"
	@echo "  triggering-<skill>  B  run_triggering.py            (LIVE — needs claude -p)"
	@echo "  process-<skill>     C  process_assertions.py       (deterministic — runs against latest events.jsonl)"
	@echo "  artifact-<skill>    D  artifact_validation.py       (deterministic — validates outputs/ files)"
	@echo "  benchmark-<skill>   E  aggregate_benchmark.py      (deterministic)"
	@echo "  report-<skill>      F  generate_report.py          (deterministic)"
	@echo "  package-<skill>     G  package_skill.py            (deterministic)"
	@echo "  review-<skill>      K  eval-viewer/generate_review --static  (deterministic)"
	@echo "  task-<skill>        H  run_task_evals.py           (LIVE — subject + grader)"
	@echo ""
	@echo "  composite-<skill>  I  composite_score.py          (deterministic — weighted score + grade)"
	@echo ""
	@echo "Meta targets:"
	@echo "  validate-all, triggering-all, process-all, artifact-all, composite-all, task-all"
	@echo ""
	@echo "Merge gate (LIVE: subject + grader; exits 2 on a regression):"
	@echo "  gate SKILL=<run key>   deterministic stages, then the task runner on with_skill"
	@echo "                         against the skill at BASE_REF, scored per case on Pass@k,"
	@echo "                         and, when the task runner exits 0, the triggering runner"
	@echo "                         on with_skill against the skill at BASE_REF, scored per query"
	@echo "  gate-all               the same for every run key with a runnable case"
	@echo "  gate-changed BASE=<commit>  the same for each run key with a skill, eval or class"
	@echo "                         file changed between BASE and HEAD (a change to a gate"
	@echo "                         file, GATE_PATHS in scripts/run_task_evals.py, gates every key)"
	@echo "  gate-stages            the deterministic stages only (no model call)"
	@echo ""
	@echo "New-skill onboarding:"
	@echo "  init-evals SKILL=<name> [SIBLINGS=\"a,b,c\"]   scaffold misc/evals/<name>/ from _template/"
	@echo "  init-evals-finalize SKILL=<name>              hygiene floor before PR (same checks CI runs)"
	@echo "  check-evals-coverage                          verify every skills/*/ has a misc/evals/*/ entry (COVERAGE_EXEMPT listed, not failed)"
	@echo "  hygiene                                       pre-flight every misc/evals/*/ (no model calls)"
	@echo ""
	@echo "Overrides: PROVIDER (bedrock), MODEL, NUM_WORKERS, RUNS_PER_QUERY,"
	@echo "           RUNS_PER_PROMPT, INCLUDE_LIVE_ONLY, KUBECONFIG_RO, WORKSPACE, BENCHMARK_DIR,"
	@echo "           HARNESS, SUBJECT_MODEL, BASE_REF, THRESHOLD, GATE_STAGES"
	@echo "Defaults : PROVIDER=$(PROVIDER) MODEL=$(MODEL) RUNS_PER_QUERY=$(RUNS_PER_QUERY) NUM_WORKERS=$(NUM_WORKERS)"
	@echo "           RUNS_PER_PROMPT=$(or $(RUNS_PER_PROMPT),the skill's regression.pass_k) INCLUDE_LIVE_ONLY=$(INCLUDE_LIVE_ONLY)"
	@echo "           HARNESS=$(HARNESS) SUBJECT_MODEL=$(or $(SUBJECT_MODEL),the runner default) BASE_REF=$(or $(BASE_REF),the runner default) THRESHOLD=$(THRESHOLD)"
	@echo "Eval runs need ~/.apex-eval (aws-config, expected-account) and the eval role: see README.md"

list-skills:
	@echo $(SKILLS)

# ---------- A  quick_validate (deterministic; plain script-mode) --------------
$(VALIDATE_T): validate-%:
	python3 $(SC_COPY)/scripts/quick_validate.py $(REPO_ROOT)/skills/$*

validate-all: $(VALIDATE_T)

# ---------- B  run_triggering (LIVE) ------------------------------------------
# Local replacement for skill-creator/scripts/run_eval.py (PLAN §1.5). Stages
# one skill per query into a mktemp sandbox with a clean HOME so plugin-level
# and user-level skill clones can't compete for trigger routing. Detects
# triggering by parsing stream-json Skill tool_use events on the canonical
# skill name. See misc/evals/scripts/run_triggering.py for the full design.
$(TRIGGERING_T): triggering-%:
	@test -f $(call triggering_json,$*) || \
	  { echo "missing: $(call triggering_json,$*)"; exit 1; }
	python3 $(EVALS_ROOT)/scripts/run_triggering.py \
	  --eval-set   $(call triggering_json,$*) \
	  --skill-path $(REPO_ROOT)/skills/$* \
	  --num-workers $(NUM_WORKERS) \
	  --runs-per-query $(RUNS_PER_QUERY) \
	  --harness $(HARNESS) $(TASK_BASE) \
	  --model $(MODEL) $(SUBJECT_ARG)

triggering-all: $(TRIGGERING_T)

# ---------- D  run_loop — not wired (PLAN §1.5) -------------------------------
# skill-creator/scripts/run_loop.py drives its inner eval via the upstream
# detector that run_triggering.py replaced; invoking it here would feed noise
# into the optimizer. The optimize-% target has been removed on purpose, and
# no make target replaces it. The local replacement is
# misc/evals/scripts/run_optimize.py, run directly (see its --help): it builds
# eval results from a saved run_triggering.py run, feeds them to
# skill-creator's improve_description.py (not run_loop.py), and validates the
# proposed description with run_triggering.py.

# ---------- E  aggregate_benchmark (deterministic) ----------------------------
# Expects BENCHMARK_DIR to contain eval-*/<config>/run-*/grading.json.
$(BENCHMARK_T): benchmark-%:
	@: $${BENCHMARK_DIR:=$(call benchmark_dir,$*)} ; \
	  test -d "$$BENCHMARK_DIR" || \
	    { echo "benchmark dir not found: $$BENCHMARK_DIR"; \
	      echo "pass BENCHMARK_DIR=<dir> containing eval-*/…/grading.json"; exit 1; } ; \
	  cd $(SC_COPY) && python3 -m scripts.aggregate_benchmark "$$BENCHMARK_DIR" \
	    --skill-name $* \
	    --skill-path $(REPO_ROOT)/skills/$*

# ---------- F  generate_report — orphaned (reads run_loop results JSON) -------
# F depends on D's output layout; with D unwired, this target has no fresh
# input. Kept for symmetry with the upstream catalogue but not used in CI
# or the scorecard flow.
$(REPORT_T): report-%:
	@: $${RESULTS_JSON:=$(call workspace_dir,$*)/results.json} ; \
	  test -f "$$RESULTS_JSON" || \
	    { echo "results JSON not found: $$RESULTS_JSON"; \
	      echo "pass RESULTS_JSON=<path> (default: <workspace>/results.json)"; exit 1; } ; \
	  cd $(SC_DIR) && python3 -m scripts.generate_report "$$RESULTS_JSON" \
	    --skill-name $* \
	    -o $(call workspace_dir,$*)/report.html

# ---------- G  package_skill (deterministic) ----------------------------------
$(PACKAGE_T): package-%:
	mkdir -p $(EVALS_ROOT)/$*/workspace
	cd $(SC_COPY) && python3 -m scripts.package_skill $(REPO_ROOT)/skills/$* $(EVALS_ROOT)/$*/workspace

# ---------- K  eval-viewer/generate_review --static (deterministic) -----------
# Expects WORKSPACE to be a directory created by run_loop (orphaned — see D).
$(REVIEW_T): review-%:
	@: $${WORKSPACE:=$(call workspace_dir,$*)} ; \
	  test -d "$$WORKSPACE" || \
	    { echo "workspace not found: $$WORKSPACE"; \
	      echo "pass WORKSPACE=<dir> (no current producer; see Makefile D note)"; exit 1; } ; \
	  python3 $(SC_DIR)/eval-viewer/generate_review.py "$$WORKSPACE" \
	    --skill-name $* \
	    --static $(call workspace_dir,$*)/review.html

# ---------- init-evals (scaffold a new misc/evals/<skill>/ from _template/) ----
# Usage:
#   make init-evals SKILL=<name>                         — 2-entry template copy (legacy path)
#   make init-evals SKILL=<name> SIBLINGS="a,b,c"        — pre-fills SIBLING_MAP placeholders
#                                                          (agent still fills in scope + negatives)
#
# The SIBLINGS= arg renders the new skill's README.md with one placeholder bullet per
# sibling between the SIBLING_MAP markers. The `- **\`sibling\`**` shape matches what
# run_all_evals.py's parser expects; the agent (or author) then fills in the scope
# blurb, adds negative-prompt entries via update_sibling_map.py, and splices the
# negative indices into each bullet. Empty SIBLINGS= falls back to the default
# 2-sibling placeholder already in _template/README.md.
init-evals:
	@if [ -z "$$SKILL" ]; then \
	  echo "usage: make init-evals SKILL=<skill-name> [SIBLINGS=\"a,b,c\"]"; \
	  exit 1; \
	fi
	$(skill_ok)
	@if [ -e "$(EVALS_ROOT)/$(SKILL)" ]; then \
	  echo "error: $(EVALS_ROOT)/$(SKILL) already exists"; \
	  exit 1; \
	fi
	@if [ ! -d "$(EVALS_ROOT)/_template" ]; then \
	  echo "error: template dir not found: $(EVALS_ROOT)/_template"; \
	  exit 1; \
	fi
	cp -r $(EVALS_ROOT)/_template $(EVALS_ROOT)/$(SKILL)
	find $(EVALS_ROOT)/$(SKILL) -type f ! -name '.gitkeep' -exec sed -i.bak 's/<REPLACE>/$(SKILL)/g' {} +
	find $(EVALS_ROOT)/$(SKILL) -name '*.bak' -delete
	@if [ -n "$(SIBLINGS)" ]; then \
	  python3 $(EVALS_ROOT)/scripts/render_siblings.py \
	    --readme $(EVALS_ROOT)/$(SKILL)/README.md \
	    --siblings "$(SIBLINGS)"; \
	fi
	@echo ""
	@echo "✓ Scaffolded $(EVALS_ROOT)/$(SKILL)/"
	@echo ""
	@echo "Next steps:"
	@echo "  1. Edit $(EVALS_ROOT)/$(SKILL)/triggering.json — add 16+ trigger prompts (≥8 positives, ≥8 negatives)"
	@echo "  2. Edit $(EVALS_ROOT)/$(SKILL)/evals.json      — add ≥2 task prompts with ≥3 expectations each"
	@echo "  3. Edit $(EVALS_ROOT)/$(SKILL)/README.md       — fill in <REPLACE> markers; update SIBLING_MAP bullets"
	@echo "  4. Run: make init-evals-finalize SKILL=$(SKILL)  — hygiene floor; same checks CI runs"

# ---------- init-evals-finalize (local mirror of the CI hygiene gate) ----------
# Runs the same hygiene pre-flight that .github/workflows/evals.yml enforces,
# scoped to one skill. No model calls, no cluster. Exits 0 when the eval set is
# ready to open a PR. Exits 1 with actionable diagnostics otherwise.
init-evals-finalize:
	@if [ -z "$$SKILL" ]; then \
	  echo "usage: make init-evals-finalize SKILL=<skill-name>"; \
	  exit 1; \
	fi
	$(skill_ok)
	python3 $(EVALS_ROOT)/scripts/check_hygiene.py --skill $(SKILL)

# ---------- H  run_task_evals (LIVE; subject + grader per prompt × config) ----
# Executes evals.json prompts under with_skill / the base arm (base_skill, or without_skill), grades each run,
# aggregates via aggregate_benchmark. Results land under <skill>/workspace/runs/
# and the workspace/latest symlink is updated. Appends a kind="task" row to
# misc/evals/history/<skill>.jsonl.
#
# Live-cluster prompts (live_only=true in evals.json) are skipped unless
# INCLUDE_LIVE_ONLY=1. When enabled, the runner also takes a read-only
# kubeconfig; the only AWS credentials handed to the subject are the
# eval-role session.
$(TASK_T): task-%:
	@test -f $(call evals_json,$*) || \
	  { echo "missing: $(call evals_json,$*)"; exit 1; }
	python3 $(EVALS_ROOT)/scripts/run_task_evals.py \
	  --skill $* \
	  --harness $(HARNESS) \
	  $(TASK_RUNS) \
	  $(TASK_BASE) \
	  --model $(MODEL) $(SUBJECT_ARG) \
	  $(TASK_LIVE)

task-all: $(TASK_T)

task-all-parallel:
	$(MAKE) -j10 $(TASK_T)

# ---------- gate (LIVE; the merge gate) ---------------------------------------
# gate SKILL=<run key>: the deterministic stages (gate-stages), then the task
# runner on HARNESS with with_skill against the skill at BASE_REF, RUNS_PER_PROMPT
# runs per case (default the skill's regression.pass_k), three runs side by
# side; then, only when the task runner exits 0, the triggering runner on
# with_skill against the skill at BASE_REF (`run_triggering.py --run-key`,
# three runs per query, up to NUM_WORKERS runs at once; a key with no trigger
# case skips it); then `regression.py --gate` on both results. A case that
# fails Pass@k fails the gate on its own; so does a trigger query that fails
# on with_skill or ran fewer than three valid runs, a pooled task pass-rate
# drop past THRESHOLD and a pooled drop past THRESHOLD in the share of
# trigger runs that triggered as expected against the skill at BASE_REF.
# Tokens and time are reported and do not block: only pass rate blocks.
# regression.py exits 2 on a regression and 1 when the run gives nothing to
# score (a runner error, a refused eval-role session, no runnable case) or
# ran other than three runs per case, never 0; through make any failure exits
# 2 (the log tells them apart). The task runner's --gate refuses a pass_k (or
# RUNS_PER_PROMPT) other than 3 before any model call, and the triggering
# stage then does not run.
# SKILL takes any run key `run_task_evals.py --list-targets` prints.
define gate_one
( out=$$(mktemp) || exit 1; tout=$$(mktemp) || { rm -f "$$out"; exit 1; }; \
  python3 $(EVALS_ROOT)/scripts/run_task_evals.py --skill $(1) --harness $(HARNESS) \
    $(TASK_BASE) $(TASK_RUNS) --model $(MODEL) $(SUBJECT_ARG) $(TASK_LIVE) --gate > "$$out"; rc=$$?; trc=0; targ=; \
  [ $$rc -ne 0 ] || { python3 $(EVALS_ROOT)/scripts/run_triggering.py --run-key $(1) --harness $(HARNESS) \
    $(TASK_BASE) --runs-per-query 3 --num-workers $(NUM_WORKERS) --model $(MODEL) $(SUBJECT_ARG) > "$$tout"; \
    trc=$$?; targ=--trigger-result; }; \
  python3 $(EVALS_ROOT)/scripts/regression.py --gate --skill $(1) --task-result "$$out" \
    $${targ:+"$$targ" "$$tout"} --threshold $(THRESHOLD); grc=$$?; \
  rm -f "$$out" "$$tout"; if [ $$grc -ne 0 ]; then exit $$grc; fi; \
  if [ $$trc -ne 0 ]; then exit $$trc; fi; exit $$rc )
endef

gate-stages:
	@echo "[gate] deterministic stages"
	$(if $(strip $(GATE_STAGES)),set -e; $(GATE_STAGES),@echo "[gate] no stage wired (GATE_STAGES is empty)")

gate:
	@if [ -z "$$SKILL" ]; then \
	  echo "usage: make gate SKILL=<run key> [HARNESS=claude|kiro|codex] [BASE_REF=<ref>] [RUNS_PER_PROMPT=3]"; \
	  exit 1; fi
	$(skill_ok)
	@$(MAKE) --no-print-directory gate-stages
	@echo "[gate] evals: $(SKILL) on $(HARNESS) against $(or $(BASE_REF),the runner default)"
	$(call gate_one,$(SKILL))

# gate_listed: gate each run key `--list-targets $(1)` prints; with none,
# print $(2) and exit $(3).
define gate_listed
@set -o pipefail; \
 keys=$$(python3 $(EVALS_ROOT)/scripts/run_task_evals.py --list-targets $(if $(filter 1,$(INCLUDE_LIVE_ONLY)),--include-live-only) $(1) \
   | python3 -c 'import json, sys; [print(json.loads(ln)["run_key"]) for ln in sys.stdin if ln.strip()]') \
   || exit 1; \
 if [ -z "$$keys" ]; then echo "$(2)"; exit $(3); fi; \
 worst=0; failed=""; \
 for k in $$keys; do \
   echo "[gate] evals: $$k on $(HARNESS) against $(or $(BASE_REF),the runner default)"; \
   $(call gate_one,$$k); rc=$$?; \
   if [ $$rc -ne 0 ]; then failed="$$failed $$k"; if [ $$rc -gt $$worst ]; then worst=$$rc; fi; fi; \
 done; \
 if [ -n "$$failed" ]; then echo "[gate] failed:$$failed"; fi; \
 exit $$worst
endef

gate-all: gate-stages
	$(call gate_listed,,[gate] no run key has a runnable case,1)

# gate-changed BASE=<commit>: gate only the run keys with a file changed
# between BASE and HEAD under the skill folder, misc/evals/<run key>/ or a
# class's evals/ folder or class.yaml (run_task_evals.py --list-targets
# --changed-since). A change to one of the gate's own files (GATE_PATHS in
# scripts/run_task_evals.py) gates every run key. A changed key with no
# runnable case, or a changed skill folder with no run key, is named as not
# gated; none left: nothing is gated and it
# exits 0. Each key's old arm is the skill at BASE.
gate-changed: BASE_REF = $(BASE)
gate-changed:
	@if [ -z "$$BASE" ]; then \
	  echo "usage: make gate-changed BASE=<commit> [HARNESS=claude|kiro|codex] [RUNS_PER_PROMPT=3]"; \
	  exit 1; fi
	@[[ "$$BASE" =~ ^[A-Za-z0-9_./-]+$$ ]] || { echo "BASE must match [A-Za-z0-9_./-]+"; exit 1; }
	@$(MAKE) --no-print-directory gate-stages
	$(call gate_listed,--changed-since "$$BASE",[gate] no run key with a runnable case changed since $$BASE: nothing gated,0)
# ---------- C  process assertions (deterministic; replay against existing runs) -
# Runs process_assertions.py against the latest events.jsonl files for a skill.
# No model calls — purely deterministic. Reads assertions from evals.json
# process_assertions field; evaluates against workspace/latest/ run data.
$(PROCESS_T): process-%:
	@test -f $(call evals_json,$*) || \
	  { echo "missing: $(call evals_json,$*)"; exit 1; }
	python3 $(EVALS_ROOT)/scripts/run_process_assertions.py \
	  --skill $*

process-all: $(PROCESS_T)

# ---------- D  artifact validation (deterministic; validates outputs/ files) --
# Runs artifact_validation.py against the latest outputs/ directories for a skill.
# No model calls — purely deterministic. Reads assertions from evals.json
# artifact_assertions field; evaluates against workspace/latest/ run data.
$(ARTIFACT_T): artifact-%:
	@test -f $(call evals_json,$*) || \
	  { echo "missing: $(call evals_json,$*)"; exit 1; }
	python3 $(EVALS_ROOT)/scripts/run_artifact_validation.py \
	  --skill $*

artifact-all: $(ARTIFACT_T)

# ---------- E  knowledge assertions (deterministic; checks text output) -------
# Runs knowledge_assertions.py against the latest events.jsonl files for a skill.
# No model calls — purely deterministic. Reads assertions from evals.json
# knowledge_assertions field; evaluates against workspace/latest/ run data.
$(KNOWLEDGE_T): knowledge-%:
	@test -f $(call evals_json,$*) || \
	  { echo "missing: $(call evals_json,$*)"; exit 1; }
	python3 $(EVALS_ROOT)/scripts/run_knowledge_assertions.py \
	  --skill $*

knowledge-all: $(KNOWLEDGE_T)

# ---------- snapshot (freeze current workspace scores into baselines/) --------
# No model calls — reads from workspace/latest/ and workspace/runs/.
# Usage: make snapshot SKILL=eks-best-practices
#        make snapshot-eks-best-practices
#        make snapshot-all
snapshot:
	@if [ -z "$$SKILL" ]; then \
	  echo "usage: make snapshot SKILL=<skill-name>"; exit 1; fi
	$(skill_ok)
	python3 $(EVALS_ROOT)/scripts/snapshot.py --skill $(SKILL)

$(SNAPSHOT_T): snapshot-%:
	python3 $(EVALS_ROOT)/scripts/snapshot.py --skill $*

snapshot-all: $(SNAPSHOT_T)

# ---------- regression (compare baseline vs current, gate on threshold) -------
# No model calls — deterministic comparison. Exits 2 on regression.
# Usage: make regression SKILL=eks-best-practices [THRESHOLD=5]
#        make regression-eks-best-practices
#        make regression-all
regression:
	@if [ -z "$$SKILL" ]; then \
	  echo "usage: make regression SKILL=<skill-name> [THRESHOLD=5]"; exit 1; fi
	$(skill_ok)
	python3 $(EVALS_ROOT)/scripts/regression.py --skill $(SKILL) --threshold $(THRESHOLD)

$(REGRESSION_T): regression-%:
	python3 $(EVALS_ROOT)/scripts/regression.py --skill $* --threshold $(THRESHOLD)

regression-all: $(REGRESSION_T)

# ---------- composite score (deterministic; reads workspace + .skilleval.yaml) -
# Computes weighted composite score from all available layers. No model calls.
# Usage: make composite SKILL=eks-best-practices
#        make composite-eks-best-practices
#        make composite-all
composite:
	@if [ -z "$$SKILL" ]; then \
	  echo "usage: make composite SKILL=<skill-name>"; exit 1; fi
	$(skill_ok)
	python3 $(EVALS_ROOT)/scripts/composite_score.py --skill $(SKILL)

$(COMPOSITE_T): composite-%:
	python3 $(EVALS_ROOT)/scripts/composite_score.py --skill $*

composite-all: $(COMPOSITE_T)

# ---------- hygiene (deterministic pre-flight; no model, no cluster) ----------
# Runs quick_validate + schema checks (triggering.json positives/negatives,
# evals.json prompt/expectation counts, SIBLING_MAP parseability and negative
# attribution) for every skill under misc/evals/. Exits non-zero on warnings.
hygiene:
	python3 $(EVALS_ROOT)/scripts/check_hygiene.py

# ---------- check-evals-coverage (every skills/*/ has a misc/evals/*/ entry) --
# COVERAGE_EXEMPT: skills with no eval set yet, printed as exempt, not failed.
# A skill leaves this list in the pull request that adds its eval set.
COVERAGE_EXEMPT := dotnet-aws-ecs ecs-architect ecs-build ecs-devops ecs-genai \
                   ecs-observability ecs-operation-review ecs-recon ecs-security
check-evals-coverage:
	@expected=$$(find $(REPO_ROOT)/skills -maxdepth 1 -mindepth 1 -type d -printf '%f\n' \
	  | grep -vx skill-creator | grep -vx terraform-skill | grep -vx apex | sort); \
	 found=$$(find $(EVALS_ROOT) -maxdepth 1 -mindepth 1 -type d -printf '%f\n' \
	  | grep -vx _template | grep -vx workspace | grep -vx scripts | grep -vx history | sort); \
	 exempt=$$(printf '%s\n' $(COVERAGE_EXEMPT) | sort); \
	 uncovered=$$(comm -23 <(echo "$$expected") <(echo "$$found")); \
	 skipped=$$(comm -12 <(echo "$$uncovered") <(echo "$$exempt")); \
	 missing=$$(comm -23 <(echo "$$uncovered") <(echo "$$exempt")); \
	 if [ -n "$$skipped" ]; then \
	   echo "Exempt (no eval set yet, not failed):"; \
	   echo "$$skipped" | sed 's/^/  - /'; \
	 fi; \
	 if [ -n "$$missing" ]; then \
	   echo "Missing misc/evals/ entries for:"; \
	   echo "$$missing" | sed 's/^/  - /'; \
	   echo ""; \
	   echo "Run: make init-evals SKILL=<name>"; \
	   exit 1; \
	 fi; \
	 echo "✓ Every skill not exempt has a misc/evals/ entry"

# ---------- eval-manifest (deterministic; generates website manifest) ---------
eval-manifest:
	python3 $(EVALS_ROOT)/scripts/generate_eval_manifest.py
