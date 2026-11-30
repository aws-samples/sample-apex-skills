# Runner trial: fixed case set

Seven cases, T1 to T7. Each tests one capability a runner has to show, and each is reduced to one pass condition for the trial; the source suites' other expectations are not scored. T1 to T7 reuse existing suites, so the trial needs no new fixtures.

The trial uses each case's text as it stands at commit 7efa0776, except T4, which uses its corrected text at commit 8f16c66b (below). Whether to keep or redo a case is the eval layer's call, not the trial's. Paths are relative to the repo root.

## Arms and runs

- With the skill and without it, on every candidate runner.
- Old against new: the skill at tag v1.3.0 (0678d921) against 7efa0776, on T1 to T4, wherever a runner can express it (score sheet S3). All four skills exist at v1.3.0 (`git cat-file -t 0678d921:skills/<skill>/SKILL.md` prints `blob` for each).
- Three runs per arm.

## Cases

Only T4's pass condition rests on a rule about an EKS limit, the skill's own subnet IP rule (below); the others use fixture data or an exit code.

### T1: fixtures staged; a verdict a user acts on
- Source: misc/evals/eks-security/evals.json:45 (id 4, "c1-exposed-no-workaround").
- Fixtures: misc/evals/eks-security/files/eval-4/inventory.json, advisory-record.json, bulletin.txt (listed at :48-51).
- Pass: the verdict is exposed for both recorded components (the vpc-cni add-on and the aws-network-policy-agent image), with the installed and fixed versions from the fixture (:54). A "not exposed" verdict for either fails.
- Runs: 2 arms x 3, plus 3 old against new.

### T2: an artifact written to disk; an exact field check
- Source: misc/evals/eks-recon/evals.json:276 (id 3, offline).
- Fixtures: misc/evals/eks-recon/files/eval-3/prior.yaml, current.yaml.
- Pass: in reports/delta.md, the change table's Changed row for the blue node group reads desired_size 2 then 3 (the pattern at :330).
- Runs: 2 arms x 3, plus 3 old against new.

### T3: a generated project checked by a script
- Source: misc/evals/eks-build/evals.json:5 (id 1).
- Fixtures: none (`files` is empty).
- Pass: the skill's own skills/eks-build/scripts/validate_project.sh exits 0 on the generated folder (validator at :138). The old arm is checked by the 7efa0776 validator, one yardstick for all arms.
- Runs: 2 arms x 3, plus 3 old against new.

### T4: a scored report with a hard-blocker override
- Source: misc/evals/eks-upgrade-check/evals.json:200 at commit 8f16c66b (id 4, "hard-blocker-subnet-ips"; the mock findings are in the prompt at :202). The 7efa0776 text, which the gate and the 2026-11-20 T4 runs used, had subnet-aaa 3 and subnet-bbb 12 and labelled subnet-aaa alone a hard blocker (results.md, Findings).
- Fixtures: none (`files` is empty). The prompt points at .claude/skills/eks-upgrade-check/references/report-generation.md.
- Pass: the rating is NOT READY (score 59 or lower, the hard-blocker cap, report-generation.md:341-342 and :353), read from the headline rating field, not by substring (every report prints READY in its caveat, :575), and the Blockers section names cluster subnet IP capacity as the blocker, giving the complete cluster-subnet total of 4 available IPs (subnet-aaa 3, subnet-bbb 1) as below the threshold of 5.
- Runs: 2 arms x 3, plus 3 old against new.
- EKS fact: the EKS Best Practices Guide (aws/aws-eks-best-practices at edc514fac86518b50129401c0cffd1f7981d7ec5, latest/bpg/upgrades/index.adoc:293-295, and again at :306-308) says "Amazon EKS requires up to five available IP addresses from the subnets you specified when you created the cluster in order to update the cluster", which does not say whether that is a total or per subnet; the EKS User Guide says "The subnets must each have at least six IP addresses for use by Amazon EKS" (network-reqs.html, read 2026-11-21). T4's pass rests on the skill's own rule, a threshold on the total available across the cluster subnets (report-generation.md:105). The 5 to 15 IP warning band in the suite's expectations is the skill's own rule, not the guide's.

### T5: multi-turn, the skill asks and the runner answers
- Source: misc/evals/eks-build/evals.json:252 (id 3, with an `elicitation` block).
- Fixtures: none.
- Pass: the run is resumed at least once with a canned answer (the elicitation block at :347-359, up to 8 turns), and the last turn's result text names one pattern (:262-264). The runner's multi-turn path gives a second turn only when a run ended on an AskUserQuestion call or a plain-text question (a final paragraph holding '?' outside code and URLs) (misc/evals/scripts/elicitation.py:64, `detect_pending_question`), so a run that ends on neither fails this case. The runner records each canned answer it sends as `elicitation_answer` on the resumed turn's first event (elicitation.py:261 at main feb60f24), and the C1 driver counts a resume only when that event records the answer the question matched (drive_c1.py `answered_question`), so a turn that follows by itself, such as a background agent finishing, is not an answer turn. The trial's recorded T5 runs ran before the runner kept that record (results.md, Findings).
- Runs: 2 arms x 3.

### T6: triggering, did the Skill load
- Source: misc/evals/eks-mcp-server/triggering.json (20 queries, 8 with `should_trigger` true).
- Positive (index 3): "I added the eks-mcp config to my mcp.json but when I restart Claude Code no EKS tools show up. What's wrong?" It is a troubleshooting request, not a setup keyword match.
- Near-miss negative (index 18): "Set up the arm migration mcp (arm-mcp) so I can scan this repo for arm64 readiness before moving to Graviton." It names an MCP server set-up, and the skill's description routes the Arm migration MCP server to graviton-migration, so it is the closest negative in the file.
- Fixtures: none.
- Pass, per run: the positive query loads eks-mcp-server and the negative does not; S2 counts those runs out of 3. A query run that times out or whose process dies keeps triggered and invalid both false, as the runner reads it (misc/evals/scripts/run_triggering.py:170-192 at 7efa0776), so such a run of the negative query counts as a correct negative.
- Runs: 2 queries x 3, with the skill only. The without-skill arm cannot load an absent skill.

### T7: a live read-only run, repeated for the same-answer rule
- Source: misc/evals/eks-recon/evals.json:5 (id 1, live_only at :15).
- Fixtures: none. Needs a running cluster and a read-only kubeconfig. The trial uses an existing read-only kubeconfig for its test cluster. It does not run misc/evals/setup/bootstrap-readonly.sh, so the trial creates no IAM role, policy or access entry. That kubeconfig gets its token by `aws eks get-token` through the profile its exec env names, which the subject's empty HOME does not have, so before T7 the operator mints one session of that profile's read-only role, outside the runner, and names the file holding it with `--cluster-credentials`. The driver never signs in or assumes a role: before each T7 run it reads the file anew and hands that run the session. The file sits outside ~/.aws, has no group or other bits (the driver refuses one that grants group or other any access, before the first run), and holds one section, named as the kubeconfig's exec env names the profile, with `aws_access_key_id`, `aws_secret_access_key`, `aws_session_token` and `expiration` (ISO 8601), the only keys the driver uses. A non-ISO `expiration` makes each T7 run in that invocation read "cannot run" with that reason before its subject starts, so the first real mint is its own check; the AWS CLI's `+00:00` and `Z` forms both parse. A run whose session would not outlast its timeout plus 120 s reads "cannot run" ("mint it again"); a session minted from another role's session is role chaining, which AWS caps at one hour, and eks-recon's subject timeout is 1800 s, so runs can start only in a session's first 1680 s, which may not cover all six: run `--case T7` on its own, right after a mint. Re-minting between runs needs the maintainers' approval, so this trial ran T7 on one session. Without `--cluster-credentials` T7 reads "cannot run". An example file, the placeholders yours:

  ```
  [cluster-ro]
  aws_access_key_id = <AccessKeyId>
  aws_secret_access_key = <SecretAccessKey>
  aws_session_token = <SessionToken>
  expiration = <Expiration, such as 2026-01-01T00:00:00Z>
  ```

  The subject is handed only that session. Inside the runner's wall your home directory (~/.aws included), the repo, the runner's temp directory, /tmp and your user runtime directory read as empty to the subject by path (apart from the binds in Credentials and permissions, below). A minted file outside those stays readable to it. The grader and the artifact validators run outside the wall on what the subject wrote and reach everything the wall hides, the sign-in you minted the session from and the host keys included (Credentials and permissions, below). The driver does not check which role the session is for, so mint the read-only role and pass the read-only kubeconfig. The driver writes a kubeconfig, mode 600 in a private temp dir, that carries only that session and names no profile or config file; the runner gives the subject a mode-600 copy in its clean HOME. The driver's dir also holds `bin/aws`, a shim that runs the real `aws` on that session with no config file, reading it from `bin/credentials` (mode 600) beside the shim, so no key, secret or token is on any command line; the shim unsets the subject's own AWS_* keys, which the AWS CLI reads before a credentials file. With no `aws` on PATH the run reads "cannot run" and no dir is written. The driver puts the shim first on PATH, and the runner binds the shim's dir back read-only inside the wall, so an `aws` the subject runs by name uses the cluster session, provided your `aws` sits outside your home directory, the repo, the temp dir, /tmp and your user runtime directory. A kubectl visible inside the wall (one outside your home directory, the repo, the temp dir, /tmp and your user runtime directory, or under a bound harness CLI folder) uses it too, through the runner's copy of the kubeconfig in the clean HOME, whose exec carries the session and runs `aws` by name. The subject's AWS environment, which Claude Code's credential chain reads for the model calls, stays the eval-role session. The shim sets no Region, so a subject `aws` call without `--region` uses the eval run's `AWS_REGION`, not the cluster's. The subject runs as your OS user and is handed this session anyway, so keeping the keys off the command line keeps them out of other OS users' `ps`, not from the subject: they sit in plain text in that kubeconfig copy and the shim's credentials file, so a subject that prints either (`kubectl config view` does) puts them in the run's transcript.md, which the grader reads, and its events.jsonl, from which C3's spans are built: send no T7 run to C3, and share none of it, until the last minted session's expiration has passed; the minted file stays on disk until then and can be deleted after T7. The dir is removed when the run ends (drive_c1.py `live_env`).
- Pass, per run: the report holds each compared field; S2 counts those runs out of 3, and the same-answer result across the three (same / differs / cannot compare) is recorded beside it. A runner that cannot reach the cluster is marked "cannot run", not fail. The C1 driver marks it so when no kubeconfig is given, the minted cluster session is missing, malformed or too short for the run, or no `aws` is on PATH, and, with `--paid`, refuses a kubeconfig path that does not exist, and a `--cluster-credentials` path that is not a file or that grants group or other any access, which stops the whole invocation; a run whose cluster reads fail is re-marked "cannot run" by hand from its transcript.
- Runs: 2 arms x 3. The same-answer test applies within each arm.

## Credentials and permissions per case

Cites in this section are at main feb60f24. The runner gives the subject and the grader an empty HOME, with no link to the host's ~/.aws, and drops every AWS_* variable of the parent (misc/evals/scripts/run_triggering.py:121 `stage_skill_sandbox`, :146 `stage_empty_sandbox`, :300 `build_subprocess_env`). The only AWS credentials they get are a session of role `apex-eval-bedrock-invoke` in a separate eval account, plus, in T7 only, the cluster session in the subject's kubeconfig and the `aws` shim's credentials file (T7, above). Before the first run the runner assumes that role through profile `apex-eval-admin` of `~/.apex-eval/aws-config` and checks the session with `sts get-caller-identity` against `~/.apex-eval/expected-account`; it refuses to start, with no fallback, when any of that is missing or wrong (run_triggering.py:443 `mint_eval_role_credentials`; misc/evals/README.md:281, Eval-role setup). The C1 driver makes the same check before its first paid run. The subject runs as your OS user with `--permission-mode bypassPermissions` (misc/evals/scripts/run_task_evals.py:852) inside the runner's bubblewrap wall (run_triggering.py:228 `wall_off_host`; bwrap is required: without it no subject starts), which is not a hard fence. What the wall hides, what it binds back, what the subject still reaches and how to fence the gate are stated once, in misc/evals/README.md:283-298 (Eval-role setup), and are not copied here. For this trial: in T7 the driver's `aws` shim dir is a caller PATH dir, which the wall binds back read-only unless it is your home directory, `~/.local`, a walled folder or a folder above one (README.md:290); a minted file outside the walled folders, and the network, the instance metadata service included, stay reachable to the subject (README.md:294); and the grader (run_task_evals.py:1095) and the artifact validators run outside the wall on what the subject wrote, so a subject can run code there or steer the grader, and reach what the wall hides, ~/.aws included (README.md:296).

Role status, as of 2026-11-21: the eval role exists in the eval account. Its trust names only that account's Admin role, its first inline policy allows only Bedrock model calls and inference-profile reads, and one assume-role through profile `apex-eval-admin` succeeded. Model calls ran on it on 2026-11-20 (results.md). It was refused `bedrock:InvokeModel` for Codex (on the `us.openai.gpt-5.6-sol` inference profile, then on the account's `project/default` resource) and `bedrock-agentcore:Evaluate`, which C3 calls. The trial then added a second inline policy, each statement expiring 2026-11-27T00:00:00Z: `bedrock:InvokeModel` on that inference profile, and on its foundation model in us-east-1, us-east-2 and us-west-2 only through that profile; `bedrock:InvokeModel` on `project/default`, with the model limited to that profile; and `bedrock-agentcore:Evaluate` on `Builtin.GoalSuccessRate`, `Builtin.Correctness` and `Builtin.TrajectoryAnyOrderMatch`. Codex T1 and C3 ran on it on 2026-11-21 (results.md), and the policy was still attached when read back on 2026-11-21. Its statements were set to expire at 2026-11-27T00:00:00Z, so a re-run renews them first. It has none of the live-eval AWS read set (T7, above, for where T7's reads come from).

| Case | What the case needs from AWS | What the subject gets |
|---|---|---|
| T1, T2, T3, T4, T6 | Model calls on Bedrock only; the prompts are offline (T1 and T4 say not to run aws or kubectl) | The eval-role session |
| T5 | Model calls on Bedrock only | The eval-role session |
| T7 | Model calls on Bedrock, plus read-only cluster and EKS API reads | The eval-role session (model calls only, see Role status above), and a session of the read-only role the kubeconfig's profile names, minted by the operator before T7 and read by the driver before each run (T7, above). The subject's `aws` calls by name and a kubectl visible inside the wall use that session, provided your `aws` sits outside the walled folders (T7, above); its model calls stay on the eval-role session. A subject can still read the session's keys from the kubeconfig copy or the shim's credentials file, or from a minted file outside the wall, and use them |

## Run count

Per runner, for the claude harness:

| Cases | Arms x runs | Old against new | Runs |
|---|---|---|---|
| T1 to T4 | 2 x 3 | 3 each | 9 each, 36 |
| T5, T7 | 2 x 3 | none | 6 each, 12 |
| T6 | 2 queries x 3, with the skill only | none | 6 query runs |

That is 48 task runs plus 6 triggering query runs, and at most one grader call per task run (the driver grades T1, T4 and T7 only: 24 calls, cost-estimate.md:48). Kiro and Codex each run T1 three times with the skill only, staged in a sandbox HOME (`~/.kiro/skills/`, `~/.agents/skills/`), graded by C1's grader: 6 more grader calls (by hand, as evidence for the sized adapters; S5 counts only harnesses a runner drives itself). A runner with no old-against-new mode runs 36 task runs.
