# SREGym seeded-fault fixtures on EKS

SREGym (https://github.com/SREGym/SREGym, MIT) plants known faults in sample apps on a Kubernetes cluster. This folder uses those plants as fixtures for our own skills: on each fixture it runs one skill's prompt through our eval runner and grades whether the skill's report names the planted object and field. It does not run SREGym's agent, judge or mitigation stage: the mitigation stage does not fit read-only skills (../sregym-feasibility.md, section 4).

Skills to be measured (no live run yet): eks-recon and eks-security. eks-operation-review is not a subject.

## Files

| File | What it holds |
|---|---|
| fixtures.json | The fixtures: each SREGym problem kept, its skill, its `root_cause`, the planted object and field, and the expectations; every problem dropped, with its reason |
| drive_sregym.py | The driver: plans the attempts, deploys, plants, runs the subject and grader, recovers and resets the cluster each attempt |
| terraform/ | The test cluster: a VPC with private subnets and one NAT gateway, an EKS cluster, one managed node group of 3 x m7i.2xlarge on AL2023 |
| results.md | Results per skill and fixture |
| ../../tests/test_drive_sregym.py | Offline tests: SREGym stubbed, no model call, no cluster, no AWS call |

## Fixtures

A problem is a fixture only when its planted state is a Kubernetes object property that eks-recon or eks-security reports, readable by the read-only ServiceAccount the subject uses (misc/evals/setup/readonly-rbac.yaml: no Secrets, no CRD group it does not list). Of SREGym-Lite's 17 problems (the `sregym-lite` set in sregym/conductor/problem_sets.py, not `sregym-lite-ia`), 6 pass; one problem outside Lite, `psa_restricted_blocks_recreation_hotel_reservation`, passes too. That gives 5 eks-recon fixtures and 2 eks-security fixtures graded on a report field. Two more Lite problems fail that test and stay in as answer-graded fixtures (`"grade": "answer"` in fixtures.json): `search_rate_retry_collapse_hotel_reservation` (eks-recon) and `finalizer_deadlock_controller_hotel_reservation` (eks-security). Their grade is that the report names the root-cause object (for the finalizer, with its missing patch permission) from SREGym's `root_cause`, which is weaker than the report-field grade the other 7 use. So 9 fixtures in all, 6 eks-recon and 3 eks-security. The other 11 problems (9 in Lite, 2 outside it) are listed in fixtures.json with their reasons. Of the 7 report-graded fixtures, four are weak or borderline for their skill (eks-recon 3 of 5, eks-security 1 of 2), and their notes say why.

## How it runs

Dry run, the default: prints one line per planned attempt and makes no model call, no cluster call and no SREGym import.

```bash
python3 misc/runner-trial/sregym-eks/drive_sregym.py --skill eks-recon
python3 -B misc/tests/test_drive_sregym.py -v
```

The tests and the driver need PyYAML. CI runs these tests in the runner-trial workflow.

A paid batch (`--paid`) holds one skill (`--skill`) and one mode (`--mode measured`: 3 runs of the with-skill and the without-skill arm per fixture, then one control attempt on a fresh deploy with no inject; `--mode sanity`: one with-skill attempt per fixture). It needs:

1. The cluster built from terraform/ in a fresh account sandbox, in us-west-2: the driver's admin kubeconfig names that fixed region, and the provider block sets no region, role, credentials or endpoints, so the caller's environment sets the region (us-west-2) and the identity. Pass `terraform output -json` as `--tf-outputs`.
2. A session you minted before the batch for the identity that built the cluster, in a 0600 file outside your home folder (`--cluster-credentials`, the drive_c1.py shape), named by `--profile`. The driver never signs in itself. Every attempt reads the session again, and one that would not outlast that attempt (2700 s plus a 120 s margin) is refused at its start and recorded `cannot run`. A batch can run longer than a session lasts, so mint the session again during the batch: until you do, each attempt records `cannot run` and is not retried, while the cluster stays up and billed.
3. The eval-role setup the runner needs for model calls (misc/evals/README.md, Eval-role setup).
4. `--out` (empty or new) and `--sregym-dir` (new or empty: the driver clones SREGym there at the pinned commit 148dded7 and its `SREGym-applications` submodule at 647cd558, and refuses a checkout whose HEAD is not 148dded7; the submodule commit follows from that HEAD).
5. For an eks-security batch, `--spend-limit-usd`: the stop counts the subjects' recorded cost only (grader calls add nothing), and the run that crosses it completes. An eks-recon batch needs no limit; one given still applies.
6. Python 3.12 or later, with SREGym's dependencies installed into the interpreter that runs the driver: the SREGym child runs on that same interpreter, and its private HOME hides packages under ~/.local. The aws CLI, git, terraform, kubectl, helm and docker must be installed.

Per batch, the driver writes an admin kubeconfig from the terraform outputs, makes an empty private HOME and a batch-scoped `SREGYM_CACHE_DIR`, and runs misc/evals/setup/bootstrap-readonly.sh once. SREGym's code runs in a child process, one per attempt, whose environment holds that HOME, the cache dir, `AWS_EC2_METADATA_DISABLED=true`, no AWS credential variables and no `SREGYM_PROFILE` from its start; kubectl, helm and bootstrap-readonly.sh run under the same environment, and the driver and the runner keep the real HOME. Per attempt it builds a fresh problem, runs SREGym's prep without Loki, the MCP server or the Kubernetes API proxy, deploys the app, plants the fault, mints a ServiceAccount token valid for one attempt, runs the subject on a read-only kubeconfig holding that token, recovers the fault (skipped when a step after the inject raised; the cleanup and reconcile then clear it), deletes the app, reconciles the cluster to its baseline and checks that nothing outside the baseline is left. A failed cleanup ends the batch: no further attempt runs, and you run the Teardown section. The driver sets no timeout on a SREGym child op, so a hung op holds the batch while the cluster stays billed. summary.json lists each fixture with no graded attempt that ran.

## Teardown

After every batch, run `terraform -chdir=misc/runner-trial/sregym-eks/terraform destroy` and check that the account holds no leftover resource: an empty Terraform state does not prove the account is clean. What survives the destroy, and its removal step:

- The SREGym clone in `--sregym-dir`: delete the directory.
- misc/evals/.secrets/kubeconfig.readonly (a long-lived ServiceAccount token for the destroyed cluster) and misc/evals/.secrets/readonly-session-policy.json, both written by bootstrap-readonly.sh: delete both files.
- Load balancers: none. At the pinned commits the two apps the fixtures use (hotel-reservation, social-network) and SREGym's observe stack create no Service of type LoadBalancer (the Prometheus server and Jaeger are NodePort), so no AWS load balancer outlives the cluster. A fixture added later on another app needs this re-checked.

## What the offline tests do not cover

The offline tests pass with any of these broken, so a change to them needs its own check: the grade rule (every expectation, not any), the spend stop and the refusal of a negative limit, the grader's expectation-count check, the summary counts, a failed subject recorded as a pass, the token duration, the submodule check and verify_checkout's sha comparison (a 7-character sha), the token file's 0600 mode, and, for the private HOME, SREGym imported in the driver's own process, AWS_PROFILE or AWS_SESSION_TOKEN passed to a child, and HOME overwritten in run_attempt or grade. Nor do they check the cost read on a failed attempt with readable events, the batch log's attempt label, summary.json on an EndpointError stop, a control's `named` label (in the record and the summary), AWS_BEARER_TOKEN_BEDROCK and AWS_SECURITY_TOKEN dropped from a child's environment, the fixtures check of an answer-graded fixture, the check that a root_cause names the planted object or its field, the fixed region, or summary.json's no_graded_attempt list.

## What the subject and SREGym can reach

- The subject runs inside the runner's bubblewrap wall with the read-only kubeconfig and the eval-role session for model calls. It sees SREGym's load generators, since SREGym's API proxy is not run; no load generator names a fault.
- SREGym's code, kubectl and helm run with the admin kubeconfig.
- SREGym's code, kubectl, helm and bootstrap-readonly.sh run as the operator's own OS user, so credential files on disk (such as ~/.aws and ~/.kube/config) stay readable to them by path: the private HOME only keeps them out of the default lookup.
- `AWS_EC2_METADATA_DISABLED=true` stops only the AWS SDKs and the AWS CLI from using an instance role. On an EC2 host every process the driver starts can still reach the metadata endpoint unless the host blocks it, and every batch record says so.
- SREGym's reconcile starts one privileged pod with the host filesystem mounted on each node, every attempt. This runs on the test cluster only; it is SREGym's cleanup, not a pattern to copy.

## Size

Estimates from ../sregym-feasibility.md (sections 3 and 4), not measurements:

- The hourly rate: about $1.3612, for the 3 nodes' 20 GiB default disks (terraform/ sets no disk size); ../sregym-feasibility.md's $1.3875 counts 3 x 100 GB disks.
- Per fixture: 8 attempts (6 measured, 1 control, 1 sanity), 2 to 6 h of cluster time at 0.25 to 0.75 h per attempt, about $2.72 to $8.17 of cluster time, and $1.08 to $35.84 of subject calls at $0.135 to $4.48 per attempt.
- For the 9 fixtures: 72 attempts, 18 to 54 h of cluster time (about $24.50 to $73.50), plus about $4.12 of build, teardown and data for each batch. Up to 4 batches (a measured and a sanity batch per skill) add about $16.49.
- Subject calls are $9.72 to $322.56. Grader calls, one per attempt, are not under the spend stop; the team's estimate is that they add at most the subject figure again.

## The team's calls

These are the team's calls, not requirements:

- Keeping `network_policy_block` as a policy-object fixture: no policy engine enforces it, and the grade reads the object.
- One NAT gateway, where the EKS Best Practices Guide suggests one per Availability Zone: the cluster lives one batch.
- A managed node group, not Auto Mode.
- CoreDNS self-managed (no `aws_eks_addon` for coredns), so no add-on update replaces a planted Corefile.
- The cluster's public API endpoint, open to 0.0.0.0/0 (the EKS default when no public access CIDR is set), so the driver reaches it from any host.
- No policy engine, no Chaos Mesh, and SREGym's own OpenEBS installer (hostPath storage is SREGym's choice).
- Skipping Loki, the MCP server and the API proxy.
- Recording the metadata endpoint as reachable rather than blocking it.
- The grader-cost estimate.
- The control attempt on a fresh deploy with no inject.
- `finalizer_deadlock_controller_hotel_reservation` running last in a batch: its failed cleanup ends the batch.
- One skill per batch.
