# SREGym seeded-fault fixtures on EKS

SREGym (https://github.com/SREGym/SREGym, MIT) plants known faults in sample apps on a Kubernetes cluster. This folder uses those plants as fixtures for our own skills: on each fixture it runs one skill's prompt through our eval runner and grades whether the skill's report names the planted object and field. It does not run SREGym's agent, judge or mitigation stage: the mitigation stage does not fit read-only skills (sregym-feasibility.md, section 4).

Skills measured: eks-recon and eks-security. eks-operation-review is not a subject.

## Files

| File | What it holds |
|---|---|
| fixtures.json | The fixtures: each SREGym problem kept, its skill, its `root_cause`, the planted object and field, and the expectations; every problem dropped, with its reason |
| drive_sregym.py | The driver: plans the attempts, deploys, plants, runs the subject and grader, recovers and resets the cluster each attempt |
| terraform/ | The test cluster: a VPC with private subnets and one NAT gateway, an EKS cluster, one managed node group of 3 x m7i.2xlarge on AL2023 |
| results.md | Results per skill and fixture |
| ../../tests/test_drive_sregym.py | Offline tests: SREGym stubbed, no model call, no cluster, no AWS call |

## Fixtures

A problem is a fixture only when its planted state is a Kubernetes object property that eks-recon or eks-security reports, readable by the read-only ServiceAccount the subject uses (misc/evals/setup/readonly-rbac.yaml: no Secrets, no CRD group it does not list). Of SREGym-Lite's 17 problems, 6 pass; one problem outside Lite, `psa_restricted_blocks_recreation_hotel_reservation`, passes too. That gives 5 eks-recon fixtures and 2 eks-security fixtures. The other 13 problems are listed in fixtures.json with their reasons. Three of the fixtures are weak or borderline for their skill, and their notes say why.

## How it runs

Dry run, the default: prints one line per planned attempt and makes no model call, no cluster call and no SREGym import.

```bash
python3 misc/runner-trial/sregym-eks/drive_sregym.py --skill eks-recon
python3 -B misc/tests/test_drive_sregym.py -v
```

The tests and the driver need PyYAML.

A paid batch (`--paid`) holds one skill (`--skill`) and one mode (`--mode measured`: 3 runs of the with-skill and the without-skill arm per fixture, then one control attempt on a fresh deploy with no inject; `--mode sanity`: one with-skill attempt per fixture). It needs:

1. The cluster built from terraform/ in a fresh account sandbox, with the region and the identity set by the caller's environment: the provider block sets no region, role, credentials or endpoints. Pass `terraform output -json` as `--tf-outputs`.
2. A session you minted before the batch for the identity that built the cluster, in a 0600 file outside your home folder (`--cluster-credentials`, the drive_c1.py shape), named by `--profile`. The driver never signs in itself. A session that would not outlast one attempt (2700 s plus a 120 s margin) is refused at that attempt's start, and the attempt is recorded `cannot run`.
3. The eval-role setup the runner needs for model calls (misc/evals/README.md, Eval-role setup).
4. `--out` (empty or new) and `--sregym-dir` (new or empty: the driver clones SREGym there at the pinned commit 148dded7 and its `SREGym-applications` submodule at 647cd558, and refuses any other commit). SREGym's own Python dependencies, kubectl, helm and docker must be installed.
5. For an eks-security batch, `--spend-limit-usd`: the stop counts the subjects' recorded cost only (grader calls add nothing), and the run that crosses it completes. An eks-recon batch has no spend stop.

Per batch, the driver writes an admin kubeconfig from the terraform outputs, makes an empty private HOME and a batch-scoped `SREGYM_CACHE_DIR`, and runs misc/evals/setup/bootstrap-readonly.sh once. SREGym's code runs in a child process, one per attempt, whose environment holds that HOME, the cache dir, `AWS_EC2_METADATA_DISABLED=true`, no AWS credential variables and no `SREGYM_PROFILE` from its start; the driver and the runner keep the real HOME. Per attempt it builds a fresh problem, runs SREGym's prep without Loki, the MCP server or the Kubernetes API proxy, deploys the app, plants the fault, mints a ServiceAccount token valid for one attempt, runs the subject on a read-only kubeconfig holding that token, recovers the fault, deletes the app, reconciles the cluster to its baseline and checks that nothing outside the baseline is left. A failed cleanup ends the batch: no further attempt runs and the cluster goes to teardown.

After every batch, destroy the cluster and check that the account holds no leftover resource: an empty Terraform state does not prove the account is clean.

## What the subject and SREGym can reach

- The subject runs inside the runner's bubblewrap wall with the read-only kubeconfig and the eval-role session for model calls. It sees SREGym's load generators, since SREGym's API proxy is not run; no load generator names a fault (fixtures.json notes).
- SREGym's code, kubectl and helm run with the admin kubeconfig.
- `AWS_EC2_METADATA_DISABLED=true` stops only the AWS SDKs and the AWS CLI from using an instance role. On an EC2 host every process the driver starts can still reach the metadata endpoint unless the host blocks it, and every batch record says so.
- SREGym's reconcile starts one privileged pod with the host filesystem mounted on each node, every attempt. This runs on the test cluster only; it is SREGym's cleanup, not a pattern to copy.

## Size

Estimates from sregym-feasibility.md (sections 3 and 4), not measurements:

- Per fixture: 8 attempts (6 measured, 1 control, 1 sanity), 2 to 6 h of cluster time at 0.25 to 0.75 h per attempt, about $2.78 to $8.33 of cluster time at $1.3875 an hour, and $1.08 to $35.84 of subject calls at $0.135 to $4.48 per attempt.
- For the 7 fixtures: 56 attempts, 14 to 42 h of cluster time (about $19.43 to $58.28), plus $4.18 of build, teardown and data for each batch. Up to 4 batches (a measured and a sanity batch per skill) add $16.72.
- Subject calls are $7.56 to $250.88. Grader calls, one per attempt, are not under the spend stop; the team's estimate is that they add at most the subject figure again.

## The team's calls

These are the team's calls, not requirements:

- Keeping `network_policy_block` as a policy-object fixture: no policy engine enforces it, and the grade reads the object.
- One NAT gateway, where the EKS Best Practices Guide suggests one per Availability Zone: the cluster lives one batch.
- A managed node group, not Auto Mode.
- CoreDNS self-managed (no `aws_eks_addon` for coredns), so no add-on update replaces a planted Corefile.
- No policy engine, no Chaos Mesh, and SREGym's own OpenEBS installer (hostPath storage is SREGym's choice).
- Skipping Loki, the MCP server and the API proxy.
- Recording the metadata endpoint as reachable rather than blocking it.
- The grader-cost estimate.
- The control attempt on a fresh deploy with no inject.
- `finalizer_deadlock_controller_hotel_reservation` running last in a batch (it is dropped as a fixture today, but the ordering stays for a fixtures.json that keeps it).
- One skill per batch.
