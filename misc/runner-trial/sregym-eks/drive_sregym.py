#!/usr/bin/env python3
"""Drive P-376: SREGym seeded-fault fixtures on an EKS test cluster, scored
with our own skills through our own runner (README.md beside this file).

For each fixture in fixtures.json the driver deploys SREGym's app, plants the
problem's fault with the problem's own `inject_fault()`, runs one skill's
subject and grader calls through the runner's functions
(run_task_evals.run_subject and run_grader, as drive_c1.py does) on a
read-only kubeconfig, then recovers and resets the cluster to its baseline.
It never runs SREGym's agent, judge, mitigation stage, MCP server, Loki or
Kubernetes API proxy.

Default: a dry run that prints one planned attempt per fixture, arm and run
and makes no model call, no cluster call and no SREGym import.
--paid starts the batch. It refuses to start without --out (empty or new),
without --skill (each batch holds one skill), and, for an eks-security
batch, without --spend-limit-usd (finite, above 0); an eks-recon batch has
no spend stop. The stop counts only the subjects' recorded cost (grader
calls add nothing) and the run that crosses the limit completes. The limit
is per invocation.

Per batch, once: the SREGym checkout at SREGYM_SHA (refused at any other
HEAD or submodule commit), the admin kubeconfig written from the terraform
outputs, the private empty HOME and the batch-scoped SREGYM_CACHE_DIR, then
misc/evals/setup/bootstrap-readonly.sh on the admin kubeconfig.

SREGym's code runs in a child process (`--sregym-worker`, one per attempt)
whose environment holds the private HOME, SREGYM_CACHE_DIR,
AWS_EC2_METADATA_DISABLED=true and live_env's KUBECONFIG, with no AWS
credential variable and no SREGYM_PROFILE, from its start, so its first
sregym import reads them. The driver and the runner functions keep the real
HOME (R-20261201-B-13 (a)); kubectl and bootstrap-readonly.sh get the same
environment as the SREGym child.

Per attempt, inside one drive_c1.live_env entry of ATTEMPT_TIMEOUT seconds
(a session that would not outlast it is refused at entry and the attempt is
recorded 'cannot run'): the endpoint check, a fresh problem instance, the
conductor's prep without Loki, the MCP server and the API proxy, the
Prometheus step with the control-plane nodeSelector override, the deploy,
the ExternalName step and the workload, `inject_fault()` and the
propagation wait (both left out on a control attempt), a short-lived token
for the evals-readonly ServiceAccount, the subject and grader calls,
`recover_fault()` (left out on a control attempt), `app.cleanup()`,
`reconcile_to_baseline()` and the baseline check. A raised `inject_fault()`
ends that fixture's attempts and still runs the reset; a raised
`recover_fault()` is recorded and still runs the reset. A raised
`app.cleanup()` or `reconcile_to_baseline()`, or a failed baseline check,
ends the batch: no further attempt runs and the cluster goes to teardown.

The subject's wall leaves the network open, so on an EC2 host every process
the driver starts can reach the instance role through the metadata endpoint
unless the host blocks it; AWS_EC2_METADATA_DISABLED stops only the AWS
SDKs and the AWS CLI from using it, and every batch record says so.

Output (--out): attempts.jsonl, one line per attempt (fixture, skill, arm,
run, kind, status, pass, tokens, total_cost_usd, inject, recover, reset,
reason), summary.json, and each run's runner files under
<fixture>/<arm>/run-<k>/.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import importlib
import importlib.util
import json
import math
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
FIXTURES = HERE / "fixtures.json"
BOOTSTRAP = REPO_ROOT / "misc" / "evals" / "setup" / "bootstrap-readonly.sh"
READONLY_KUBECONFIG = REPO_ROOT / "misc" / "evals" / ".secrets" / "kubeconfig.readonly"

SREGYM_URL = "https://github.com/SREGym/SREGym.git"
SREGYM_SHA = "148dded7ca2737ded1085e7dc7bbf2a8fcfe7861"
SREGYM_APPS = "SREGym-applications"
SREGYM_APPS_SHA = "647cd5584632460c260019f85ab008b64a799ad3"   # the submodule commit SREGYM_SHA records

SKILLS = ("eks-recon", "eks-security")
SPEND_STOP_SKILLS = ("eks-security",)   # R409: no cost cap on recon
ARMS = ("with_skill", "without_skill")
RUNS = 3
ATTEMPT_TIMEOUT = 2700   # one attempt's prep, deploy, run, recovery and reset (plan section 4, 45 min)
GRADER_TIMEOUT = 600
SA_NAMESPACE, SA_NAME = "kube-system", "evals-readonly"
LAST_FIXTURE = "finalizer_deadlock_controller_hotel_reservation"   # its failed cleanup ends a batch
PROFILE_VAR = "SREGYM_PROFILE"

# The 5 Prometheus components SREGym's values pin to control-plane nodes
# (sregym/observer/prometheus/prometheus/values.yaml:387, :1440, :1462, :1492,
# :1507 @ SREGYM_SHA). EKS workers never carry that label, so a null removes the
# key (Helm deep-merges maps, so {} would keep it); tolerations are left as set.
CONTROL_PLANE_LABEL = "node-role.kubernetes.io/control-plane"
PROMETHEUS_SELECTOR_KEYS = ("server", "alertmanager", "kube-state-metrics",
                            "prometheus-pushgateway", "prometheus-blackbox-exporter")

AWS_CREDENTIAL_VARS = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE",
                       "AWS_DEFAULT_PROFILE", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE",
                       "AWS_WEB_IDENTITY_TOKEN_FILE", "AWS_ROLE_ARN", "AWS_CONTAINER_CREDENTIALS_FULL_URI",
                       "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", "AWS_CONTAINER_AUTHORIZATION_TOKEN")
METADATA_NOTE = ("metadata endpoint reachable: not blocked on this host; AWS_EC2_METADATA_DISABLED=true "
                 "stops only the AWS SDKs and CLI")


def _load_drive_c1():
    spec = importlib.util.spec_from_file_location("drive_c1", HERE.parent / "drive_c1.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


drive_c1 = _load_drive_c1()   # stdlib imports only; live_env, LiveSessionError and last_result are reused


class BatchEnd(RuntimeError):
    """A failed cleanup: no further attempt runs in this batch."""


class CheckoutError(RuntimeError):
    """The SREGym checkout is missing or not at the pinned commits."""


class EndpointError(RuntimeError):
    """The admin kubeconfig does not point at the batch's cluster."""


# ---------- fixtures and the plan ---------------------------------------------


def load_fixtures(path: Path = FIXTURES) -> dict:
    return json.loads(Path(path).read_text())


def validate_fixtures(data: dict) -> list[str]:
    """The schema problems in fixtures.json, empty when it validates."""
    errors = []
    allowed = set(data.get("lite_ids") or []) | set(data.get("accepted_outside_lite") or [])
    if len(data.get("lite_ids") or []) != 17:
        errors.append(f"lite_ids holds {len(data.get('lite_ids') or [])} ids, want SREGym-Lite's 17")
    if set(data.get("prompts") or {}) != set(SKILLS):
        errors.append("prompts must hold one prompt for each of eks-recon and eks-security")
    seen = set()
    for i, fx in enumerate(data.get("fixtures") or []):
        pid = fx.get("problem_id")
        where = f"fixture {i} ({pid})"
        if pid not in allowed:
            errors.append(f"{where}: not a Lite id or an accepted outside-Lite id")
        if pid in seen:
            errors.append(f"{where}: listed twice")
        seen.add(pid)
        if fx.get("skill") not in SKILLS:
            errors.append(f"{where}: skill {fx.get('skill')!r} is not eks-recon or eks-security")
        planted = fx.get("planted") or {}
        for key in ("kind", "name", "field"):
            if not str(planted.get(key) or "").strip():
                errors.append(f"{where}: planted.{key} is empty")
        if not str(fx.get("root_cause") or "").strip():
            errors.append(f"{where}: no root_cause")
        exps = [e for e in fx.get("expectations") or [] if str(e).strip()]
        if not exps:
            errors.append(f"{where}: no expectation")
        elif not any(planted.get("name", "") in e and planted.get("field", "") in e for e in exps):
            errors.append(f"{where}: no expectation names the planted object and field")
        if planted.get("name") and planted["name"] not in fx.get("root_cause", "") and planted.get("field", "") not in fx.get("root_cause", ""):
            errors.append(f"{where}: neither the planted object nor its field appears in root_cause")
    if not data.get("fixtures"):
        errors.append("no fixtures")
    dropped = {d.get("problem_id") for d in data.get("dropped") or []}
    for d in data.get("dropped") or []:
        if not str(d.get("reason") or "").strip():
            errors.append(f"dropped {d.get('problem_id')}: no reason")
    unaccounted = set(data.get("lite_ids") or []) - seen - dropped
    if unaccounted:
        errors.append(f"Lite ids neither kept nor dropped: {', '.join(sorted(unaccounted))}")
    return errors


def ordered(fixtures: list[dict]) -> list[dict]:
    """Fixtures in file order, with LAST_FIXTURE moved last (its failed cleanup ends a batch)."""
    return [f for f in fixtures if f["problem_id"] != LAST_FIXTURE] + \
           [f for f in fixtures if f["problem_id"] == LAST_FIXTURE]


def plan_attempts(fixtures: list[dict], mode: str) -> list[dict]:
    """Every attempt of a batch, grouped by fixture. measured: RUNS runs of each arm, then one
    control (with_skill, a fresh deploy with no inject); sanity: one with_skill attempt."""
    plan = []
    for fx in ordered(fixtures):
        base = {"fixture": fx["problem_id"], "skill": fx["skill"]}
        if mode == "sanity":
            plan.append({**base, "arm": "with_skill", "run": 1, "kind": "graded"})
            continue
        plan += [{**base, "arm": arm, "run": k, "kind": "graded"} for k in range(1, RUNS + 1) for arm in ARMS]
        plan.append({**base, "arm": "with_skill", "run": 1, "kind": "control"})
    return plan


# ---------- the SREGym checkout ----------------------------------------------


def git_out(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise CheckoutError(f"git {' '.join(args)} failed in {repo}: {r.stderr.strip()}")
    return r.stdout.strip()


def verify_checkout(repo: Path) -> None:
    """Refuse a SREGym checkout whose HEAD is not SREGYM_SHA or whose recorded
    SREGym-applications commit is not SREGYM_APPS_SHA."""
    head = git_out(repo, "rev-parse", "HEAD")
    if head != SREGYM_SHA:
        raise CheckoutError(f"SREGym checkout {repo} is at {head}, not the pinned {SREGYM_SHA}")
    line = git_out(repo, "ls-tree", "HEAD", SREGYM_APPS)
    if SREGYM_APPS_SHA not in line.split():
        raise CheckoutError(f"{SREGYM_APPS} in {repo} records {line or 'nothing'}, not {SREGYM_APPS_SHA}")


def checkout_sregym(dest: Path) -> Path:
    """Clone SREGym at SREGYM_SHA with its submodule into dest (a new or empty dir), then verify it."""
    dest.mkdir(parents=True, exist_ok=True)
    for argv in (["git", "clone", "--no-checkout", SREGYM_URL, str(dest)],
                 ["git", "-C", str(dest), "checkout", "--detach", SREGYM_SHA],
                 ["git", "-C", str(dest), "submodule", "update", "--init", SREGYM_APPS]):
        r = subprocess.run(argv, capture_output=True, text=True)
        if r.returncode != 0:
            raise CheckoutError(f"{' '.join(argv[:3])} failed: {r.stderr.strip()}")
    verify_checkout(dest)
    return dest


# ---------- process environment and kubeconfigs -----------------------------


def prepare_process_env(batch_dir: Path) -> dict:
    """Make the batch's private empty HOME and its SREGYM_CACHE_DIR (the baseline file lives
    there, sregym/paths.py:12). The driver's own os.environ is not changed: child_env carries
    them to the SREGym child, kubectl and bootstrap-readonly.sh. Returns the paths."""
    home, cache = batch_dir / "home", batch_dir / "sregym-cache"
    home.mkdir(mode=0o700, parents=True)
    cache.mkdir(mode=0o700, parents=True)
    return {"home": home, "cache": cache}


def child_env(live: dict, paths: dict) -> dict:
    """The env for the SREGym child, kubectl, helm and bootstrap-readonly.sh: the driver's env
    with no AWS credential variable and no SREGYM_PROFILE (so is_svelte() reads false: SREGym's
    full profile), the private HOME (sregym/paths.py:4 reads it at import), SREGYM_CACHE_DIR,
    AWS_EC2_METADATA_DISABLED=true and live_env's KUBECONFIG. live_env's PATH (its aws shim on
    the admin session) is never passed."""
    env = {k: v for k, v in os.environ.items() if k not in AWS_CREDENTIAL_VARS + (PROFILE_VAR,)}
    env.update({"HOME": str(paths["home"]), "SREGYM_CACHE_DIR": str(paths["cache"]),
                "AWS_EC2_METADATA_DISABLED": "true", "KUBECONFIG": live["KUBECONFIG"]})
    return env


def write_admin_kubeconfig(outputs: dict, profile: str, region: str, path: Path) -> Path:
    """The input admin kubeconfig from `terraform output -json`: one user whose exec runs
    `aws eks get-token` with AWS_PROFILE, the shape drive_c1.live_env rewrites onto the
    session the operator minted (--cluster-credentials)."""
    val = lambda k: outputs[k]["value"] if isinstance(outputs.get(k), dict) else outputs[k]  # noqa: E731
    name, endpoint, ca = val("cluster_name"), val("cluster_endpoint"), val("cluster_certificate_authority_data")
    cfg = {"apiVersion": "v1", "kind": "Config", "current-context": name,
           "clusters": [{"name": name, "cluster": {"server": endpoint, "certificate-authority-data": ca}}],
           "contexts": [{"name": name, "context": {"cluster": name, "user": name}}],
           "users": [{"name": name, "user": {"exec": {
               "apiVersion": "client.authentication.k8s.io/v1beta1", "command": "aws",
               "args": ["eks", "get-token", "--cluster-name", name, "--region", region],
               "env": [{"name": "AWS_PROFILE", "value": profile}]}}}]}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f)
    return path


def kubeconfig_server(path: str) -> str | None:
    import yaml
    try:
        cfg = yaml.safe_load(Path(path).read_text())
        ctx = next(c["context"] for c in cfg["contexts"] if c["name"] == cfg["current-context"])
        return next(c["cluster"]["server"] for c in cfg["clusters"] if c["name"] == ctx["cluster"])
    except (OSError, yaml.YAMLError, KeyError, TypeError, StopIteration):
        return None


def check_endpoint(kubeconfig: str, endpoint: str) -> None:
    """Refuse a kubeconfig whose current cluster server is not the batch's cluster_endpoint."""
    server = kubeconfig_server(kubeconfig)
    if server != endpoint:
        raise EndpointError(f"kubeconfig {kubeconfig} points at {server!r}, not the batch's cluster {endpoint!r}")


def mint_readonly_kubeconfig(env: dict, dest_dir: Path, run=subprocess.run) -> Path:
    """A copy of kubeconfig.readonly whose user holds a token minted now for the evals-readonly
    ServiceAccount, valid for ATTEMPT_TIMEOUT seconds, in place of the Secret's long-lived one."""
    import yaml
    r = run(["kubectl", "-n", SA_NAMESPACE, "create", "token", SA_NAME, f"--duration={ATTEMPT_TIMEOUT}s"],
            capture_output=True, text=True, env=env, timeout=60)
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"kubectl create token failed: {(r.stderr or '').strip()}")
    cfg = yaml.safe_load(READONLY_KUBECONFIG.read_text())
    for user in cfg["users"]:
        user["user"] = {"token": r.stdout.strip()}
    path = dest_dir / "kubeconfig.readonly"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f)
    return path


def write_prometheus_override(dest_dir: Path) -> Path:
    """The Helm values file that sets the control-plane nodeSelector key to null on the 5
    components (R-20261201-B-8 (a))."""
    path = dest_dir / "prometheus-nodeselector-override.yaml"
    path.write_text("".join(f"{k}:\n  nodeSelector:\n    {CONTROL_PLANE_LABEL}: null\n"
                            for k in PROMETHEUS_SELECTOR_KEYS))
    return path


# ---------- SREGym ------------------------------------------------------------


def load_sregym(checkout: Path) -> SimpleNamespace:
    """Import SREGym from the checkout, in the SREGym child (worker_main), whose env child_env built."""
    for var in ("HOME", "SREGYM_CACHE_DIR"):
        if var not in os.environ:
            raise RuntimeError(f"{var} is not set: the SREGym child starts with child_env's environment")
    sys.path.insert(0, str(checkout))
    conductor = importlib.import_module("sregym.conductor.conductor")
    cluster_state = importlib.import_module("sregym.service.cluster_state")
    paths = importlib.import_module("sregym.paths")
    kubectl = importlib.import_module("sregym.service.kubectl")
    return SimpleNamespace(
        pod_timeout=kubectl.WAIT_FOR_POD_READY_TIMEOUT,
        new_conductor=lambda: conductor.Conductor(conductor.ConductorConfig(deploy_loki=False)),
        ClusterStateManager=cluster_state.ClusterStateManager,
        protected_namespaces=frozenset(cluster_state.PROTECTED_NAMESPACES),
        is_chaos=cluster_state._is_chaos_mesh_resource,
        is_preserved=cluster_state._is_preserved_infra_resource,
        baseline_file=paths.CLUSTER_BASELINE_STATE_FILE)


# The baseline's name sets, the reconcile's skip rules for each (cluster_state.py:300-419 @ SREGYM_SHA).
SET_FIELDS = {"namespaces": None, "cluster_roles": "ClusterRole", "cluster_role_bindings": "ClusterRoleBinding",
              "persistent_volumes": None, "storage_classes": "StorageClass", "crds": "CustomResourceDefinition",
              "validating_webhook_configs": "ValidatingWebhookConfiguration",
              "mutating_webhook_configs": "MutatingWebhookConfiguration",
              "validating_admission_policies": None, "validating_admission_policy_bindings": None}
SYSTEM_NAME_FIELDS = ("cluster_roles", "cluster_role_bindings")
KEPT_LABEL_PREFIXES = ("kubernetes.io/", "node.kubernetes.io/", "node-role.kubernetes.io/")


def baseline_diff(base: dict, now: dict, protected: frozenset, is_chaos, is_preserved) -> list[str]:
    """What is in the cluster now and not in the baseline, leaving out what reconcile itself keeps;
    and node labels, taints and the CoreDNS data that differ. Both are ClusterBaseline.to_json() dicts.
    Names only: an in-place edit of an object that keeps its name is not seen."""
    diffs = []
    for fld, kind in SET_FIELDS.items():
        for name in sorted(set(now.get(fld) or []) - set(base.get(fld) or [])):
            if fld == "namespaces" and name in protected:
                continue
            if fld in SYSTEM_NAME_FIELDS and name.startswith(("system:", "kubeadm:")):
                continue
            if kind and (is_chaos(name) or is_preserved(kind, name)):
                continue
            diffs.append(f"{fld}: {name} is not in the baseline")
    keep = lambda labels: {k: v for k, v in (labels or {}).items() if not k.startswith(KEPT_LABEL_PREFIXES)}  # noqa: E731
    base_labels, now_labels = base.get("node_labels") or {}, now.get("node_labels") or {}
    for node in sorted(set(base_labels) | set(now_labels)):
        if keep(base_labels.get(node)) != keep(now_labels.get(node)):
            diffs.append(f"node_labels: {node} differs from the baseline")
    base_taints, now_taints = base.get("node_taints") or {}, now.get("node_taints") or {}
    for node in sorted(set(base_taints) | set(now_taints)):
        if (base_taints.get(node) or []) != (now_taints.get(node) or []):
            diffs.append(f"node_taints: {node} differs from the baseline")
    if (base.get("coredns_configmap_data") or {}) != (now.get("coredns_configmap_data") or {}):
        diffs.append("coredns_configmap_data differs from the baseline")
    return diffs


def prep(c, sg, override: Path, step) -> None:
    """The conductor's per-run prep and deploy_app() infrastructure steps (conductor.py:753-768,
    :1448-1549 @ SREGYM_SHA), with no Loki, no MCP server and no API proxy, and the Prometheus
    step given the nodeSelector override. Full profile only (no SREGYM_PROFILE)."""
    step("dependency_check")
    c.dependency_check(["kubectl", "helm", "docker"])
    step("fix_kubernetes")
    c.fix_kubernetes()
    step("undeploy_leftovers")
    c.undeploy_app()
    step("baseline")
    if not c._baseline_captured:
        if not c.cluster_state.load_baseline_state(sg.baseline_file):
            c.cluster_state.save_baseline_state(sg.baseline_file)
        c._baseline_captured = True
    step("pod_networking")
    c.kubectl.assert_pod_networking()
    step("metrics_server")
    if not c._metrics_server_configured():
        c.kubectl.exec_command("kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/"
                               "releases/latest/download/components.yaml")
        c.kubectl.exec_command(
            "kubectl -n kube-system patch deployment metrics-server --type=json -p='["
            '{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"},'
            '{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-preferred-address-types=InternalIP"}'
            "]'")
        c.kubectl.core_v1_api.patch_namespaced_service(
            "metrics-server", "kube-system",
            [{"op": "replace", "path": "/spec/selector", "value": {"k8s-app": "metrics-server"}}], _request_timeout=10)
    c.kubectl.wait_for_ready("kube-system")
    c._wait_for_infrastructure_ready("metrics-server", c._metrics_server_configured)
    step("openebs")
    if not c._openebs_ready(False):
        c._preflight_openebs_udev_mount()
        c.kubectl.exec_command("kubectl apply -f https://openebs.github.io/charts/openebs-operator.yaml")
        c.kubectl.exec_command("kubectl patch storageclass openebs-hostpath "
                               '-p \'{"metadata":{"annotations":{"storageclass.kubernetes.io/is-default-class":"true"}}}\'')
        c.kubectl.apps_v1_api.patch_namespaced_daemon_set(
            "openebs-ndm", "openebs", [{"op": "add", "path": "/spec/template/spec/nodeSelector", "value": {}}],
            _request_timeout=10)
    c.kubectl.exec_command_checked(
        "kubectl delete pods -n openebs -l app=sregym-image-preload --ignore-not-found=true --grace-period=0 "
        f"--wait=true --timeout={sg.pod_timeout}s", timeout=sg.pod_timeout + 10)
    c.kubectl.wait_for_ready("openebs")
    c._wait_for_infrastructure_ready("OpenEBS", lambda: c._openebs_ready(False))
    c._preload_openebs_helper_image()
    c._ensure_openebs_device_storageclass()
    step("prometheus")
    cfg = dict(c.prometheus.helm_configs)
    # Helm.install joins extra_args unquoted into a shell=True command (sregym/service/helm.py:54, :56).
    cfg["extra_args"] = [*cfg.get("extra_args", []), "-f", shlex.quote(str(override))]
    c.prometheus.helm_configs = cfg
    c.prometheus.deploy()
    step("jaeger")
    c.jaeger.deploy()
    step("otel")
    c.otel_collector.deploy()


def deploy(c, problem, step) -> None:
    """conductor.py:1561-1589: the app, the ExternalName services, the workload."""
    namespaces = getattr(problem.app, "namespaces", None) or [problem.app.namespace]
    train_ticket = problem.app.__class__.__name__ == "TrainTicket"
    if train_ticket:
        for ns in namespaces:
            c.kubectl.exec_command(f"kubectl create namespace {ns} --dry-run=client -o yaml | kubectl apply -f -")
            c.jaeger.create_external_name_service(ns)
    step("deploy")
    problem.app.deploy()
    step("external_name")
    if not train_ticket:
        for ns in namespaces:
            c.jaeger.create_external_name_service(ns)
    if problem.run_default_workload:
        step("start_workload")
        problem.app.start_workload()


def reset(c, problem, sg, step) -> list[str]:
    """Undeploy, reconcile and the baseline check. Raises BatchEnd on a failed cleanup."""
    step("cleanup")
    try:
        problem.app.cleanup()
    except Exception as e:
        raise BatchEnd(f"app.cleanup: {type(e).__name__}: {e}") from None
    step("reconcile")
    try:
        c.cluster_state.reconcile_to_baseline()
    except Exception as e:
        raise BatchEnd(f"reconcile_to_baseline: {type(e).__name__}: {e}") from None
    step("baseline_check")
    try:
        now = sg.ClusterStateManager(c.kubectl).capture_baseline().to_json()
        diffs = baseline_diff(c.cluster_state.baseline.to_json(), now, sg.protected_namespaces,
                              sg.is_chaos, sg.is_preserved)
    except Exception as e:
        raise BatchEnd(f"baseline check could not read the cluster: {type(e).__name__}: {e}") from None
    if diffs:
        raise BatchEnd("baseline check failed: " + "; ".join(diffs))
    return diffs


# ---------- the SREGym child --------------------------------------------------


class SregymError(RuntimeError):
    """An exception SREGym's code raised in the child, as "<type>: <message>"."""


def sregym_op(state: dict, sg, op: str, args: dict) -> dict:
    """One SREGym step of an attempt, run where SREGym was imported (the child). The reply is
    JSON: the step names, whether a problem instance exists, and the step's outcome."""
    steps, out = [], {}
    try:
        if op == "begin":
            steps.append("problem_instance")
            c = state["c"] = sg.new_conductor()
            problem = state["problem"] = c.problems.get_problem_instance(args["fixture"])
            c.problem, c.problem_id = problem, args["fixture"]
            prep(c, sg, Path(args["override"]), steps.append)
            deploy(c, problem, steps.append)
        elif op == "inject":
            steps.append("inject")
            try:
                state["problem"].inject_fault()
                out.update(inject="ok", propagation_s=state["problem"].propagation_duration_s)
            except Exception as e:
                out["inject"] = f"raised {type(e).__name__}: {e}"
        elif op == "recover":
            steps.append("recover")
            try:
                state["problem"].recover_fault()
                out["recover"] = "ok"
            except Exception as e:
                out["recover"] = f"raised {type(e).__name__}: {e}"
        elif op == "reset":
            try:
                reset(state["c"], state["problem"], sg, steps.append)
            except BatchEnd as e:
                out["batch_end"] = str(e)
        else:
            out["error"] = f"ValueError: unknown op {op!r}"
    except SystemExit as e:   # SREGym's KubeCtl exits when it cannot load a kubeconfig (kubectl.py:51-55)
        out["exit"] = e.code
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
    return {**out, "steps": steps, "built": state.get("problem") is not None}


def worker_main(checkout: Path) -> int:
    """`drive_sregym.py --sregym-worker <checkout>`: import SREGym, then answer one JSON request
    line per op on stdin. SREGym's own output and its children's go to stderr, so stdout carries
    only the replies."""
    proto_in, proto_out = os.fdopen(os.dup(0), "r"), os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    sg, state = load_sregym(checkout), {}
    proto_out.write(json.dumps({"ready": True}) + "\n")
    for line in proto_in:
        req = json.loads(line)
        proto_out.write(json.dumps(sregym_op(state, sg, req["op"], req.get("args") or {})) + "\n")
    return 0


@contextlib.contextmanager
def child_sregym(checkout: Path, env: dict):
    """The SREGym child for one attempt, started with env (child_env). Yields an object whose
    call(op, args) returns sregym_op's reply. A child that does not start or dies ends the batch."""
    p = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--sregym-worker", str(checkout)],
                         env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def call(op: str, args: dict) -> dict:
        try:
            p.stdin.write(json.dumps({"op": op, "args": args}) + "\n")
            p.stdin.flush()
            line = p.stdout.readline()
        except BrokenPipeError:
            line = ""
        if not line:
            raise BatchEnd(f"SREGym child exited during {op} (rc {p.poll()})")
        return json.loads(line)
    try:
        if not json.loads(p.stdout.readline() or "{}").get("ready"):
            raise BatchEnd(f"SREGym child did not start (rc {p.poll()})")
        yield SimpleNamespace(call=call)
    finally:
        with contextlib.suppress(BrokenPipeError):
            p.stdin.close()
        try:
            p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()


# ---------- one attempt and one batch ----------------------------------------


def grade(runner, fx: dict, prompt: str, item: dict, run_dir: Path, ro_kubeconfig: Path, model: str) -> dict:
    """The subject and grader calls, as drive_c1.run_one and grade_task make them."""
    skill_dir = REPO_ROOT / "skills" / fx["skill"]
    name, _ = runner.read_skill_meta(skill_dir)
    subj = runner.run_subject(
        prompt=prompt, skill_name=name, repo_skill_dir=skill_dir, with_skill=item["arm"] != "without_skill",
        model=model, timeout=runner.subject_timeout(fx["skill"]), run_dir=run_dir,
        extra_env={"KUBECONFIG": str(ro_kubeconfig)}, elicitation=runner.no_elicitation(),
        skill_eval_dir=REPO_ROOT / "misc" / "evals" / fx["skill"], eval_id=None, fixture_files=None)
    out = {"total_cost_usd": drive_c1.last_result(run_dir / "events.jsonl")[0].get("total_cost_usd")}
    timing = run_dir / "timing.json"
    if timing.exists():
        t = json.loads(timing.read_text())
        out["tokens"] = {k: v for k, v in t.items() if k.endswith("_tokens") or k == "token_source"}
    if not subj.get("ok"):
        return {**out, "status": "error", "reason": f"subject: {subj.get('reason')}"}
    grading = runner.run_grader(expectations=fx["expectations"], transcript_path=Path(subj["transcript_path"]),
                                outputs_dir=Path(subj["outputs_dir"]), run_dir=run_dir, model=model,
                                timeout=GRADER_TIMEOUT)
    if "error" in grading:
        return {**out, "status": "error", "reason": f"grader: {grading['error']}"}
    if len(grading["expectations"]) != len(fx["expectations"]):
        return {**out, "status": "error",
                "reason": f"grader returned {len(grading['expectations'])} expectations, want {len(fx['expectations'])}"}
    ok = all(e.get("passed") for e in grading["expectations"])
    return {**out, "status": "ran", "pass": ok,
            "reason": f"grader {sum(bool(e.get('passed')) for e in grading['expectations'])}/{len(fx['expectations'])}"}


def run_attempt(ctx: SimpleNamespace, fx: dict, item: dict) -> dict:
    """One attempt (module docstring). Raises BatchEnd on a failed cleanup, EndpointError on a
    kubeconfig for another cluster."""
    rec = {**item, "status": None, "pass": None, "tokens": None, "total_cost_usd": None,
           "inject": None, "recover": None, "reset": None, "reason": None}
    step = lambda name: ctx.steps.append((item["fixture"], item["kind"], name))  # noqa: E731
    run_dir = ctx.out / item["fixture"] / (item["arm"] if item["kind"] == "graded" else "control") / f"run-{item['run']}"
    attempt_tmp = Path(tempfile.mkdtemp(prefix="p376-attempt-"))   # mode 700
    ctx.attempt_dirs.append(attempt_tmp)
    try:
        with ctx.live_env(str(ctx.admin_kubeconfig), ctx.credentials, ATTEMPT_TIMEOUT) as live:
            check_endpoint(live["KUBECONFIG"], ctx.endpoint)
            env = child_env(live, ctx.env_paths)
            graded = item["kind"] == "graded"
            with ctx.open_sregym(env) as sr:
                built = {"v": False}

                def call(op: str, **args) -> dict:
                    r = sr.call(op, args)
                    ctx.steps.extend((item["fixture"], item["kind"], s) for s in r["steps"])
                    built["v"] = r["built"]
                    if "exit" in r:
                        raise SystemExit(r["exit"])
                    if "batch_end" in r:
                        raise BatchEnd(r["batch_end"])
                    if "error" in r:
                        raise SregymError(r["error"])
                    return r
                try:
                    call("begin", fixture=item["fixture"], override=str(ctx.override))
                    if graded:
                        r = call("inject")
                        rec["inject"] = r["inject"]
                        if rec["inject"] != "ok":
                            rec.update(status="error",
                                       reason="inject_fault raised; this fixture's remaining attempts are not run")
                            ctx.skip_fixtures.add(item["fixture"])
                        else:
                            step("propagation_wait")
                            ctx.sleep(r["propagation_s"])
                    if rec["status"] is None:
                        step("readonly_token")
                        ro = mint_readonly_kubeconfig(env, attempt_tmp, run=ctx.run)
                        step("subject_and_grader")
                        rec.update(grade(ctx.runner, fx, ctx.prompts[fx["skill"]], item, run_dir, ro, ctx.model))
                    if graded and rec["inject"] == "ok":
                        rec["recover"] = call("recover")["recover"]
                except BatchEnd:
                    raise
                except Exception as e:
                    if rec["status"] is None:
                        what = str(e) if isinstance(e, SregymError) else f"{type(e).__name__}: {e}"
                        rec.update(status="error", reason=f"attempt: {what}")
                if not built["v"]:
                    return rec   # nothing was deployed: no conductor or problem instance was built
                try:
                    call("reset")
                    rec["reset"] = "ok"
                except BatchEnd as e:
                    rec["reset"] = f"failed: {e}"
                    raise
    except drive_c1.LiveSessionError as e:
        rec.update(status="cannot run", reason=f"admin session: {e}")
    finally:
        shutil.rmtree(attempt_tmp, ignore_errors=True)
    return rec


def run_batch(ctx: SimpleNamespace, fixtures: list[dict], plan: list[dict]) -> dict:
    """Bootstrap, then every planned attempt until the plan ends, the spend stop is reached or a
    failed cleanup ends the batch. Removes the batch's SREGYM_CACHE_DIR and HOME at the end."""
    by_id = {f["problem_id"]: f for f in fixtures}
    records, spent, ended = [], 0.0, None
    try:
        with ctx.live_env(str(ctx.admin_kubeconfig), ctx.credentials, ATTEMPT_TIMEOUT) as live:
            check_endpoint(live["KUBECONFIG"], ctx.endpoint)
            r = ctx.run(["bash", str(BOOTSTRAP)], capture_output=True, text=True, env=child_env(live, ctx.env_paths), timeout=600)
            if r.returncode != 0:
                raise RuntimeError(f"bootstrap-readonly.sh exited {r.returncode}: {(r.stderr or '').strip()[-400:]}")
        with (ctx.out / "attempts.jsonl").open("w") as log:
            for item in plan:
                if ended:
                    rec = {**item, "status": "not run", "pass": None, "reason": f"batch ended: {ended}"}
                elif item["fixture"] in ctx.skip_fixtures:
                    rec = {**item, "status": "not run", "pass": None, "reason": "inject_fault raised earlier"}
                elif ctx.spend_limit is not None and spent >= ctx.spend_limit:
                    rec = {**item, "status": "not run", "pass": None,
                           "reason": f"spend limit ${ctx.spend_limit} reached (${spent:.2f})"}
                else:
                    try:
                        rec = run_attempt(ctx, by_id[item["fixture"]], item)
                    except BatchEnd as e:
                        ended = str(e)
                        rec = {**item, "status": "error", "pass": None, "reset": f"failed: {e}",
                               "reason": "failed cleanup: no further attempt in this batch"}
                    except SystemExit as e:   # SREGym's KubeCtl exits when it cannot load a kubeconfig (kubectl.py:51-55)
                        ended = f"SREGym exited ({e.code})"
                        rec = {**item, "status": "error", "pass": None, "reason": ended}
                    spent += rec.get("total_cost_usd") or 0.0
                records.append(rec)
                log.write(json.dumps(rec) + "\n")
                log.flush()
                print(f"[p376] {rec['fixture']} {rec['kind']} {rec['arm']} run-{rec['run']}: {rec['status']} "
                      f"pass={rec.get('pass')} subject spend ${spent:.2f} {rec.get('reason') or ''}", file=sys.stderr)
    finally:
        for d in (ctx.env_paths["cache"], ctx.env_paths["home"]):
            shutil.rmtree(d, ignore_errors=True)
    summary = {"skill": ctx.skill, "mode": ctx.mode, "sregym_pin": SREGYM_SHA, "model": ctx.model,
               "runner_head": ctx.head, "spend_limit_usd": ctx.spend_limit, "subject_cost_usd": round(spent, 4),
               "batch_ended": ended, "metadata_endpoint": METADATA_NOTE, "fixtures": {}}
    for rec in records:
        cell = summary["fixtures"].setdefault(rec["fixture"], {}).setdefault(
            f"{rec['kind']}:{rec['arm']}", {"pass": 0, "ran": 0, "statuses": []})
        cell["ran"] += rec["status"] == "ran"
        cell["pass"] += bool(rec.get("pass"))
        cell["statuses"].append(rec["status"])
    (ctx.out / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


# ---------- command line ------------------------------------------------------


def load_runner() -> SimpleNamespace:
    """The runner's functions, as drive_c1.load_runner imports them. No model call on import."""
    base = drive_c1.load_runner()
    from elicitation import ElicitationConfig   # on sys.path from drive_c1.load_runner
    base.no_elicitation = lambda: ElicitationConfig.from_dict(None)
    return base


def main(argv: list[str] | None = None, runner: SimpleNamespace | None = None) -> int:
    p = argparse.ArgumentParser(description="Drive P-376's SREGym fixtures (README.md beside this file). "
                                            "Dry run by default: prints the planned attempts, makes no model or "
                                            "cluster call and imports no SREGym code.")
    p.add_argument("--fixtures", type=Path, default=FIXTURES)
    p.add_argument("--skill", choices=SKILLS, help="the one skill this batch runs (required with --paid)")
    p.add_argument("--mode", choices=("measured", "sanity"), default="measured")
    p.add_argument("--paid", action="store_true", help="start the batch (cluster writes, model calls, billed)")
    p.add_argument("--out", type=Path, help="output dir, empty or new (required with --paid)")
    p.add_argument("--spend-limit-usd", type=float, help="the subject spend stop, per invocation "
                                                         "(required with --paid for eks-security)")
    p.add_argument("--tf-outputs", type=Path, help="`terraform output -json` of the batch's cluster")
    p.add_argument("--profile", help="the AWS profile name the admin kubeconfig's exec names; its session "
                                     "is read from --cluster-credentials, never from a config file")
    p.add_argument("--region", default="us-west-2")
    p.add_argument("--cluster-credentials", help="0600 file outside the home folder holding the admin session "
                                                 "you minted for --profile (drive_c1.py --cluster-credentials shape)")
    p.add_argument("--sregym-dir", type=Path, help="new or empty scratch dir for the SREGym checkout")
    args = p.parse_args(argv)

    data = load_fixtures(args.fixtures)
    errors = validate_fixtures(data)
    if errors:
        print("fixtures.json does not validate: " + "; ".join(errors), file=sys.stderr)
        return 2
    fixtures = [f for f in data["fixtures"] if not args.skill or f["skill"] == args.skill]
    plan = plan_attempts(fixtures, args.mode)
    if not args.paid:
        for it in plan:
            print(f"{it['fixture']} {it['skill']} {it['kind']} {it['arm']} run-{it['run']}")
        print(f"dry run: {len(plan)} attempts planned, no model call made")
        return 0

    if not args.skill:
        print("--paid refused: needs --skill (each batch holds one skill)", file=sys.stderr)
        return 2
    missing = [f for f, v in (("--out", args.out), ("--tf-outputs", args.tf_outputs), ("--profile", args.profile),
                               ("--cluster-credentials", args.cluster_credentials),
                               ("--sregym-dir", args.sregym_dir)) if v is None]
    if args.skill in SPEND_STOP_SKILLS and args.spend_limit_usd is None:
        missing.append("--spend-limit-usd")
    limit = args.spend_limit_usd
    if missing or (limit is not None and not (math.isfinite(limit) and limit > 0)):
        print(f"--paid refused: needs {', '.join(missing) or 'a finite --spend-limit-usd above 0'}", file=sys.stderr)
        return 2
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        print(f"--paid refused: --out {args.out} is not an empty or new directory", file=sys.stderr)
        return 2
    if args.sregym_dir.exists() and any(args.sregym_dir.iterdir()):
        print(f"--paid refused: --sregym-dir {args.sregym_dir} is not new or empty", file=sys.stderr)
        return 2
    creds = Path(args.cluster_credentials).resolve()
    if not creds.is_file() or creds.stat().st_mode & 0o077:
        print(f"--paid refused: --cluster-credentials {creds} is not a 0600 file", file=sys.stderr)
        return 2
    outputs = json.loads(args.tf_outputs.read_text())
    endpoint = outputs["cluster_endpoint"]["value"] if isinstance(outputs["cluster_endpoint"], dict) \
        else outputs["cluster_endpoint"]
    args.out.mkdir(parents=True, exist_ok=True)
    batch_dir = Path(tempfile.mkdtemp(prefix="p376-batch-"))   # mode 700
    try:
        checkout = checkout_sregym(args.sregym_dir)
        admin = write_admin_kubeconfig(outputs, args.profile, args.region, batch_dir / "kubeconfig.admin")
        runner = runner or load_runner()
        head = drive_c1.runner_head()
        model = runner.default_model()
        timeouts = [(GRADER_TIMEOUT, "the grader timeout")] + [
            (runner.subject_timeout(args.skill), f"{args.skill}/.skilleval.yaml")]
        runner.start_eval_session(*max(timeouts, key=lambda t: t[0]))
        env_paths = prepare_process_env(batch_dir)
        ctx = SimpleNamespace(
            out=args.out, skill=args.skill, mode=args.mode, runner=runner, model=model, head=head,
            open_sregym=lambda env: child_sregym(checkout, env),
            admin_kubeconfig=admin, credentials=str(creds), endpoint=endpoint, live_env=drive_c1.live_env,
            override=write_prometheus_override(batch_dir), prompts=data["prompts"], spend_limit=limit,
            env_paths=env_paths, run=subprocess.run, sleep=time.sleep,
            steps=[], attempt_dirs=[], skip_fixtures=set())
        summary = run_batch(ctx, fixtures, plan)
    except (CheckoutError, EndpointError, RuntimeError) as e:
        print(f"batch stopped: {e}", file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(batch_dir, ignore_errors=True)
    print(json.dumps(summary, indent=2))
    return 1 if summary["batch_ended"] else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--sregym-worker"]:
        sys.exit(worker_main(Path(sys.argv[2])))
    sys.exit(main())
