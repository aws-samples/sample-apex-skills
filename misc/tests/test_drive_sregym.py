"""Offline tests for misc/runner-trial/sregym-eks/: the driver, fixtures.json and the
Terraform static facts.

No model call, no claude process, no cluster, no AWS call and no SREGym import: SREGym's
classes are stubbed, the checkout test uses a throwaway git repo, and fixtures.json is checked
against SREGym-Lite's ids copied below from sregym/conductor/problem_sets.py:3-21 @ 148dded7.
Run: python3 -B misc/tests/test_drive_sregym.py -v
SREGYM_EKS_DRIVER, SREGYM_EKS_FIXTURES and SREGYM_EKS_TF_DIR point the tests at another copy of the driver,
fixtures.json or the terraform dir (the must-fail checks run them on broken copies).
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[2]
TRIAL = ROOT / "misc" / "runner-trial" / "sregym-eks"
DRIVER = Path(os.environ.get("SREGYM_EKS_DRIVER", TRIAL / "drive_sregym.py"))
FIXTURES = Path(os.environ.get("SREGYM_EKS_FIXTURES", TRIAL / "fixtures.json"))
TF_DIR = Path(os.environ.get("SREGYM_EKS_TF_DIR", TRIAL / "terraform"))

SPEC = importlib.util.spec_from_file_location("drive_sregym", DRIVER)
ds = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ds)

# sregym/conductor/problem_sets.py:3-21 @ 148dded7ca2737ded1085e7dc7bbf2a8fcfe7861
SREGYM_LITE = (
    "cronjob_sidecar_blocks_completion_hotel_reservation",
    "edge_request_filter_cpu_saturation",
    "network_policy_block",
    "env_variable_shadowing_astronomy_shop",
    "mutating_webhook_resource_limits_social_network",
    "finalizer_deadlock_controller_hotel_reservation",
    "kafka_poison_pill_hol_block",
    "internal_traffic_policy_local_astronomy_shop",
    "service_dns_resolution_failure_social_network",
    "service_wrong_pod_selection_hotel_reservation",
    "namespace_memory_limit",
    "valkey_auth_disruption",
    "secret_rotation_stale_env_credentials_astronomy_shop",
    "unschedulable_incorrect_port_assignment",
    "duplicate_pvc_mounts_social_network",
    "rolling_update_misconfigured_social_network",
    "search_rate_retry_collapse_hotel_reservation",
)
ENDPOINT = "https://ABC.gr7.us-west-2.eks.amazonaws.com"
BASE = {"namespaces": ["default", "kube-system"], "cluster_roles": ["evals-readonly"],
        "cluster_role_bindings": ["evals-readonly"], "persistent_volumes": [], "storage_classes": ["gp2"],
        "crds": [], "validating_webhook_configs": [], "mutating_webhook_configs": [],
        "validating_admission_policies": [], "validating_admission_policy_bindings": [],
        "node_labels": {"n1": {"kubernetes.io/hostname": "n1", "team": "a"}},
        "node_taints": {"n1": []}, "coredns_configmap_data": {"Corefile": "x"}}


def write_kubeconfig(path, server=ENDPOINT, exec_user=False):
    user = ({"exec": {"command": "aws", "args": ["eks", "get-token"], "env": [{"name": "AWS_PROFILE", "value": "p"}]}}
            if exec_user else {"token": "secret-token"})
    cfg = {"apiVersion": "v1", "kind": "Config", "current-context": "c",
           "clusters": [{"name": "c", "cluster": {"server": server, "certificate-authority-data": "Q0E="}}],
           "contexts": [{"name": "c", "context": {"cluster": "c", "user": "u"}}],
           "users": [{"name": "u", "user": user}]}
    Path(path).write_text(json.dumps(cfg))
    return path


class World:
    """Stubbed SREGym, runner, subprocess and live_env, recording every call in order."""

    def __init__(self, tmp, **fail):
        self.tmp, self.fail, self.calls, self.instances = Path(tmp), fail, [], 0
        self.now = json.loads(json.dumps(BASE))
        self.children, self.live_timeouts, self.prometheus_cfg, self.sregym_envs = [], [], [], []
        self.kc = write_kubeconfig(self.tmp / "live-kubeconfig")

    def rec(self, name):
        self.calls.append(name)
        if self.fail.get(name):
            raise RuntimeError(f"{name} failed")

    def problem(self):
        w = self
        app = SimpleNamespace(namespace="hotel-reservation", deploy=lambda: w.rec("deploy"),
                              start_workload=lambda: w.rec("start_workload"), cleanup=lambda: w.rec("app.cleanup"))
        return SimpleNamespace(app=app, run_default_workload=True, propagation_duration_s=7,
                               inject_fault=lambda: w.rec("inject_fault"), recover_fault=lambda: w.rec("recover_fault"))

    def conductor(self):
        w = self
        rec = lambda n: (lambda *a, **k: w.rec(n))  # noqa: E731

        def get_instance(pid):
            w.instances += 1
            w.rec("problem_instance")
            return w.problem()

        def prom_deploy():
            w.prometheus_cfg.append(dict(c.prometheus.helm_configs))
            w.rec("prometheus")

        cluster_state = SimpleNamespace(load_baseline_state=lambda p: False, save_baseline_state=rec("save_baseline"),
                                        reconcile_to_baseline=rec("reconcile_to_baseline"),
                                        baseline=SimpleNamespace(to_json=lambda: BASE))
        kubectl = SimpleNamespace(assert_pod_networking=rec("pod_networking"), exec_command=rec("exec"),
                                  exec_command_checked=rec("exec"), wait_for_ready=rec("wait_ready"),
                                  core_v1_api=SimpleNamespace(patch_namespaced_service=rec("patch")),
                                  apps_v1_api=SimpleNamespace(patch_namespaced_daemon_set=rec("patch")))
        c = SimpleNamespace(
            problems=SimpleNamespace(get_problem_instance=get_instance), kubectl=kubectl, cluster_state=cluster_state,
            _baseline_captured=False, dependency_check=rec("dependency_check"), fix_kubernetes=rec("fix_kubernetes"),
            undeploy_app=rec("undeploy_leftovers"), _metrics_server_configured=lambda: True,
            _wait_for_infrastructure_ready=rec("wait_infra"), _openebs_ready=lambda svelte: True,
            _preflight_openebs_udev_mount=rec("udev"), _preload_openebs_helper_image=rec("preload"),
            _ensure_openebs_device_storageclass=rec("device_sc"),
            prometheus=SimpleNamespace(helm_configs={"release_name": "prometheus"}, deploy=prom_deploy),
            jaeger=SimpleNamespace(deploy=rec("jaeger"), create_external_name_service=rec("external_name")),
            otel_collector=SimpleNamespace(deploy=rec("otel")), loki=SimpleNamespace(deploy=rec("loki")),
            mcp_server=SimpleNamespace(deploy=rec("mcp_server")), start_k8s_proxy=rec("k8s_proxy"))
        return c

    def sg(self):
        w = self

        def capture(kubectl):
            w.rec("baseline_capture")
            return SimpleNamespace(capture_baseline=lambda: SimpleNamespace(to_json=lambda: w.now))
        return SimpleNamespace(new_conductor=self.conductor, ClusterStateManager=capture,
                               protected_namespaces=frozenset({"kube-system", "default", "openebs"}),
                               is_chaos=lambda n: "chaos-mesh" in n, is_preserved=lambda k, n: False,
                               baseline_file=self.tmp / "baseline.json", pod_timeout=60)

    @contextlib.contextmanager
    def open_sregym(self, env):
        """The SREGym child in this process: the driver's own sregym_op on the stubbed SREGym,
        each reply passed through JSON as the real child's is."""
        self.sregym_envs.append(env)
        sg, state = self.sg(), {}
        yield SimpleNamespace(call=lambda op, args: json.loads(json.dumps(ds.sregym_op(state, sg, op, args))))

    def run(self, argv, **kw):
        self.children.append((argv, kw.get("env")))
        if argv[:2] == ["kubectl", "-n"]:
            self.rec("readonly_token")
            return SimpleNamespace(returncode=0, stdout="minted-token\n", stderr="")
        self.rec("bootstrap")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    @contextlib.contextmanager
    def live_env(self, kubeconfig, credentials, timeout):
        self.live_timeouts.append(timeout)
        yield {"KUBECONFIG": str(self.kc), "PATH": "/shim-bin:/usr/bin"}

    def runner(self):
        w = self

        def run_subject(**kw):
            w.rec("run_subject")
            w.subject_env = kw["extra_env"]
            d = kw["run_dir"]
            (d / "outputs").mkdir(parents=True, exist_ok=True)
            (d / "transcript.md").write_text("t")
            (d / "events.jsonl").write_text(json.dumps({"type": "result", "total_cost_usd": 0.5}) + "\n")
            return {"ok": True, "transcript_path": str(d / "transcript.md"), "outputs_dir": str(d / "outputs")}

        def run_grader(**kw):
            w.rec("run_grader")
            return {"expectations": [{"passed": True} for _ in kw["expectations"]]}
        return SimpleNamespace(read_skill_meta=lambda d: (d.name, ""), run_subject=run_subject, run_grader=run_grader,
                               subject_timeout=lambda s: 1800, no_elicitation=lambda: None)

    def ctx(self, out, live_env=None):
        home, cache = self.tmp / "home", self.tmp / "cache"
        home.mkdir(exist_ok=True)
        cache.mkdir(exist_ok=True)
        return SimpleNamespace(
            out=Path(out), skill="eks-recon", mode="measured", runner=self.runner(), open_sregym=self.open_sregym,
            model="m",
            head="h", admin_kubeconfig=self.tmp / "admin", credentials="creds", endpoint=ENDPOINT,
            live_env=live_env or self.live_env, override=ds.write_prometheus_override(self.tmp),
            prompts={"eks-recon": "p", "eks-security": "q"}, spend_limit=None,
            env_paths={"home": home, "cache": cache}, run=self.run, sleep=lambda s: self.calls.append(f"sleep {s}"),
            skip_fixtures=set())


def fixture(pid, skill="eks-recon"):
    return {"problem_id": pid, "skill": skill, "expectations": ["names obj field"],
            "planted": {"kind": "K", "name": "obj", "field": "field"}, "root_cause": "obj field"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        ro = write_kubeconfig(self.dir / "kubeconfig.readonly")
        patcher = mock.patch.object(ds, "READONLY_KUBECONFIG", Path(ro))
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {})
        env.start()
        self.addCleanup(env.stop)

    def batch(self, fixtures, plan, **fail):
        w = World(self.dir, **fail)
        ctx = w.ctx(self.dir / "out")
        ctx.out.mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            summary = ds.run_batch(ctx, fixtures, plan)
        recs = [json.loads(line) for line in (ctx.out / "attempts.jsonl").read_text().splitlines()]
        return w, ctx, summary, recs


class TestDryRunAndRefusals(Base):
    def test_dry_run_prints_one_line_per_attempt_and_calls_no_model(self):
        data = ds.load_fixtures(FIXTURES)
        out = io.StringIO()
        with mock.patch.object(ds, "load_runner", side_effect=AssertionError("runner loaded")), \
                mock.patch.object(ds, "load_sregym", side_effect=AssertionError("sregym imported")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(ds.main([], fixtures_path=FIXTURES), 0)
        lines = out.getvalue().splitlines()
        want = len(data["fixtures"]) * (ds.RUNS * len(ds.ARMS) + 1)
        self.assertEqual(len(lines) - 1, want)
        self.assertEqual(lines[-1], f"dry run: {want} attempts planned, no model call made")
        for fx in data["fixtures"]:
            for arm in ds.ARMS:
                for k in range(1, ds.RUNS + 1):
                    self.assertIn(f"{fx['problem_id']} {fx['skill']} graded {arm} run-{k}", lines)
            self.assertIn(f"{fx['problem_id']} {fx['skill']} control with_skill run-1", lines)

    def paid_args(self, skill, limit=None):
        creds = self.dir / "creds"
        creds.write_text("[p]\n")
        creds.chmod(0o600)
        tf = self.dir / "tf.json"
        tf.write_text(json.dumps({"cluster_endpoint": {"value": ENDPOINT}, "cluster_name": {"value": "c"},
                                  "cluster_certificate_authority_data": {"value": "Q0E="}}))
        argv = ["--paid", "--skill", skill, "--out", str(self.dir / "out"),
                "--tf-outputs", str(tf), "--profile", "p", "--cluster-credentials", str(creds),
                "--sregym-dir", str(self.dir / "sregym")]
        return argv + (["--spend-limit-usd", str(limit)] if limit is not None else [])

    def run_main(self, argv):
        err = io.StringIO()
        with mock.patch.object(ds, "checkout_sregym", side_effect=ds.CheckoutError("past the refusals")), \
                mock.patch.object(ds, "load_runner", side_effect=AssertionError("runner loaded")), \
                contextlib.redirect_stderr(err):
            code = ds.main(argv, fixtures_path=FIXTURES)
        return code, err.getvalue()

    def test_paid_refuses_without_out(self):
        argv = self.paid_args("eks-recon")
        i = argv.index("--out")
        code, err = self.run_main(argv[:i] + argv[i + 2:])
        self.assertEqual(code, 2)
        self.assertIn("--paid refused: needs --out", err)

    def test_paid_eks_security_refuses_without_spend_limit(self):
        code, err = self.run_main(self.paid_args("eks-security"))
        self.assertEqual(code, 2)
        self.assertIn("--spend-limit-usd", err)
        self.assertNotIn("past the refusals", err)

    def test_paid_eks_recon_passes_the_check_with_no_limit(self):
        code, err = self.run_main(self.paid_args("eks-recon"))
        self.assertIn("batch stopped: past the refusals", err)
        self.assertNotIn("--paid refused", err)
        self.assertEqual(code, 2)

    def test_paid_eks_security_with_limit_passes_the_check(self):
        code, err = self.run_main(self.paid_args("eks-security", limit=71.68))
        self.assertIn("past the refusals", err)


class TestCheckout(Base):
    def test_refuses_a_checkout_not_at_the_pin(self):
        repo = self.dir / "repo"
        repo.mkdir()
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t"}
        for argv in (["git", "init", "-q"], ["git", "commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(argv, cwd=repo, env=env, check=True, capture_output=True)
        with self.assertRaisesRegex(ds.CheckoutError, "not the pinned"):
            ds.verify_checkout(repo)


class TestFixtures(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURES.read_text())

    def test_fixtures_json_validates(self):
        self.assertEqual(ds.validate_fixtures(self.data), [])
        self.assertEqual(tuple(self.data["lite_ids"]), SREGYM_LITE)

    def test_a_removed_expectation_fails_validation(self):
        broken = json.loads(json.dumps(self.data))
        broken["fixtures"][0]["expectations"] = []
        self.assertTrue(ds.validate_fixtures(broken))

    def test_a_non_lite_id_fails_validation(self):
        broken = json.loads(json.dumps(self.data))
        broken["fixtures"][0]["problem_id"] = "not_a_problem"
        self.assertTrue(ds.validate_fixtures(broken))


class TestPlan(unittest.TestCase):
    def test_finalizer_fixture_runs_last_in_each_batch(self):
        fxs = ds.load_fixtures(FIXTURES)["fixtures"][::-1]   # reversed, so file order alone cannot pass
        self.assertIn(ds.LAST_FIXTURE, [f["problem_id"] for f in fxs])
        for mode in ("measured", "sanity"):
            plan = ds.plan_attempts(fxs, mode)
            last = [i for i, it in enumerate(plan) if it["fixture"] == ds.LAST_FIXTURE]
            self.assertEqual(last, list(range(len(plan) - len(last), len(plan))), mode)


class TestAttempt(Base):
    def test_one_attempt_makes_its_calls_in_order(self):
        w, ctx, summary, recs = self.batch([fixture("p")], [{"fixture": "p", "skill": "eks-recon", "arm": "with_skill",
                                                             "run": 1, "kind": "graded"}])
        self.assertEqual(recs[0]["status"], "ran")
        order = ["problem_instance", "dependency_check", "deploy", "external_name", "start_workload", "inject_fault",
                 "run_subject", "run_grader", "recover_fault", "app.cleanup", "reconcile_to_baseline",
                 "baseline_capture"]
        got = [c for c in w.calls if c in order]
        self.assertEqual(got, order)
        self.assertIn("sleep 7", w.calls)

    def test_baseline_diff_flags_a_change(self):
        args = (frozenset({"kube-system"}), lambda n: False, lambda k, n: False)
        self.assertEqual(ds.baseline_diff(BASE, BASE, *args), [])
        for change in (lambda d: d["namespaces"].append("observe"),
                       lambda d: d["cluster_roles"].append("configmap-cleanup-controller"),
                       lambda d: d["node_labels"]["n1"].update(team="b"),
                       lambda d: d["node_taints"]["n1"].append({"key": "x"}),
                       lambda d: d["coredns_configmap_data"].update(Corefile="y")):
            now = json.loads(json.dumps(BASE))
            change(now)
            self.assertTrue(ds.baseline_diff(BASE, now, *args))
        kept = json.loads(json.dumps(BASE))
        kept["namespaces"].append("kube-system")
        kept["cluster_roles"].append("system:x")
        kept["node_labels"]["n1"]["node.kubernetes.io/x"] = "1"
        self.assertEqual(ds.baseline_diff(BASE, kept, *args), [])

    def two_fixture_plan(self):
        return [fixture("p"), fixture("q")], (
            [{"fixture": "p", "skill": "eks-recon", "arm": "with_skill", "run": k, "kind": "graded"} for k in (1, 2)]
            + [{"fixture": "q", "skill": "eks-recon", "arm": "with_skill", "run": 1, "kind": "graded"}])

    def test_raised_cleanup_ends_the_batch(self):
        fxs, plan = self.two_fixture_plan()
        w, ctx, summary, recs = self.batch(fxs, plan, **{"app.cleanup": True})
        self.assertTrue(summary["batch_ended"])
        self.assertEqual([r["status"] for r in recs], ["ran", "not run", "not run"])   # the graded run is kept
        self.assertTrue(recs[0]["reset"].startswith("failed"))
        self.assertEqual(w.instances, 1)

    def test_failed_baseline_check_ends_the_batch(self):
        fxs, plan = self.two_fixture_plan()
        w = World(self.dir)
        w.now["namespaces"].append("leftover")
        ctx = w.ctx(self.dir / "out")
        ctx.out.mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            summary = ds.run_batch(ctx, fxs, plan)
        self.assertIn("baseline check failed", summary["batch_ended"] or "")
        self.assertEqual(w.instances, 1)

    def test_control_attempt_skips_inject_wait_and_recover(self):
        w, ctx, summary, recs = self.batch([fixture("p")], [{"fixture": "p", "skill": "eks-recon",
                                                             "arm": "with_skill", "run": 1, "kind": "control"}])
        for name in ("inject_fault", "recover_fault"):
            self.assertNotIn(name, w.calls)
        self.assertFalse([c for c in w.calls if c.startswith("sleep")])
        self.assertIn("run_subject", w.calls)
        self.assertEqual(w.calls[-3:], ["app.cleanup", "reconcile_to_baseline", "baseline_capture"])

    def test_raised_inject_is_recorded_reset_then_next_fixture(self):
        fxs, plan = self.two_fixture_plan()
        w = World(self.dir)
        real = w.problem
        n = {"i": 0}

        def problem():
            p = real()
            n["i"] += 1
            if n["i"] == 1:
                p.inject_fault = lambda: (w.calls.append("inject_fault"), (_ for _ in ()).throw(RuntimeError("x")))
            return p
        w.problem = problem
        ctx = w.ctx(self.dir / "out")
        ctx.out.mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            ds.run_batch(ctx, fxs, plan)
        recs = [json.loads(line) for line in (ctx.out / "attempts.jsonl").read_text().splitlines()]
        self.assertTrue(recs[0]["inject"].startswith("raised"))
        self.assertEqual(recs[0]["reset"], "ok")
        self.assertEqual(recs[1]["status"], "not run")
        self.assertEqual(recs[2]["status"], "ran")
        first = w.calls[:w.calls.index("baseline_capture") + 1]
        self.assertNotIn("run_subject", first)
        self.assertNotIn("recover_fault", first)
        self.assertEqual(first[-3:], ["app.cleanup", "reconcile_to_baseline", "baseline_capture"])

    def test_raised_recovery_is_recorded_and_reset_still_runs(self):
        w, ctx, summary, recs = self.batch([fixture("p")], [{"fixture": "p", "skill": "eks-recon",
                                                             "arm": "with_skill", "run": 1, "kind": "graded"}],
                                           recover_fault=True)
        self.assertTrue(recs[0]["recover"].startswith("raised"))
        self.assertEqual(recs[0]["reset"], "ok")
        self.assertEqual(w.calls[-3:], ["app.cleanup", "reconcile_to_baseline", "baseline_capture"])

    def test_unreadable_events_on_a_failed_subject_still_records_and_resets(self):
        w = World(self.dir)
        runner = w.runner()

        def run_subject(**kw):
            w.rec("run_subject")
            kw["run_dir"].mkdir(parents=True, exist_ok=True)
            (kw["run_dir"] / "events.jsonl").write_bytes(b'{"type": "result"}\n\xe2\x82')
            raise RuntimeError("subject failed")
        runner.run_subject = run_subject
        ctx = w.ctx(self.dir / "out")
        ctx.runner = runner
        ctx.out.mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            ds.run_batch(ctx, [fixture("p")], [{"fixture": "p", "skill": "eks-recon", "arm": "with_skill",
                                               "run": 1, "kind": "graded"}])
        recs = [json.loads(line) for line in (ctx.out / "attempts.jsonl").read_text().splitlines()]
        self.assertEqual(recs[0]["status"], "error")
        self.assertIsNone(recs[0]["total_cost_usd"])
        self.assertEqual(recs[0]["reset"], "ok")
        self.assertTrue((ctx.out / "summary.json").exists())

    def test_raised_reconcile_ends_the_batch(self):
        fxs, plan = self.two_fixture_plan()
        w, ctx, summary, recs = self.batch(fxs, plan, reconcile_to_baseline=True)
        self.assertIn("reconcile_to_baseline", summary["batch_ended"])
        self.assertEqual([r["status"] for r in recs][1:], ["not run", "not run"])


class TestEnvironment(Base):
    def test_batch_cache_home_and_mkdtemp_attempt_dirs_are_removed_and_each_attempt_is_fresh(self):
        fxs, plan = TestAttempt.two_fixture_plan(self)
        made, real = [], tempfile.mkdtemp
        with mock.patch.object(ds.tempfile, "mkdtemp", side_effect=lambda **k: made.append(real(**k)) or made[-1]):
            w, ctx, summary, recs = self.batch(fxs, plan)
        self.assertFalse(ctx.env_paths["cache"].exists())
        self.assertFalse(ctx.env_paths["home"].exists())
        self.assertEqual(w.instances, 3)
        self.assertEqual(w.calls.count("readonly_token"), 3)
        self.assertEqual(len(made), 3)
        self.assertFalse(any(Path(d).exists() for d in made))
        self.assertTrue(w.subject_env["KUBECONFIG"].endswith("kubeconfig.readonly"))

    def test_prepare_process_env_sets_a_batch_scoped_cache_dir(self):
        before = os.environ.get("SREGYM_CACHE_DIR")
        a, b = self.dir / "a", self.dir / "b"
        pa, pb = ds.prepare_process_env(a), ds.prepare_process_env(b)
        self.assertNotEqual(pa["cache"], pb["cache"])
        self.assertTrue(pa["cache"].is_dir() and pb["cache"].is_dir())
        live = {"KUBECONFIG": "kc"}
        self.assertEqual(ds.child_env(live, pa)["SREGYM_CACHE_DIR"], str(pa["cache"]))
        self.assertEqual(ds.child_env(live, pb)["SREGYM_CACHE_DIR"], str(pb["cache"]))
        self.assertEqual(os.environ.get("SREGYM_CACHE_DIR"), before)

    def test_endpoint_check_refuses_another_cluster(self):
        kc = write_kubeconfig(self.dir / "other", server="https://OTHER.eks.amazonaws.com")
        with self.assertRaises(ds.EndpointError):
            ds.check_endpoint(str(kc), ENDPOINT)
        ds.check_endpoint(str(write_kubeconfig(self.dir / "same")), ENDPOINT)

    def test_children_get_live_kubeconfig_never_its_path_and_metadata_disabled_for_the_sdk(self):
        os.environ.update({"AWS_ACCESS_KEY_ID": "k", "PATH": "/usr/bin"})
        kubeconfig_before = os.environ.get("KUBECONFIG")
        fxs, plan = TestAttempt.two_fixture_plan(self)
        w, ctx, summary, recs = self.batch(fxs, plan)
        self.assertTrue(w.children)
        self.assertEqual(len(w.sregym_envs), 3)   # one SREGym child per attempt
        for env in [env for _, env in w.children] + w.sregym_envs:
            self.assertEqual(env["AWS_EC2_METADATA_DISABLED"], "true")
            self.assertEqual(env["KUBECONFIG"], str(w.kc))
            self.assertEqual(env["HOME"], str(ctx.env_paths["home"]))
            self.assertNotIn("/shim-bin", env.get("PATH", ""))
            self.assertNotIn("AWS_ACCESS_KEY_ID", env)
        self.assertEqual(os.environ.get("KUBECONFIG"), kubeconfig_before)
        self.assertNotIn("/shim-bin", os.environ["PATH"])

    def test_the_sregym_child_sees_the_private_home_and_the_driver_keeps_the_real_one(self):
        """A real --sregym-worker child imports a stub sregym, which records
        what it sees at import; the driver's own HOME and Path.home() stay the real ones."""
        stub = self.dir / "stub"
        record = ("import os, json, pathlib\n"
                  "SEEN = {k: os.environ.get(k) for k in ('HOME', 'SREGYM_CACHE_DIR', 'AWS_EC2_METADATA_DISABLED',"
                  " 'AWS_SECRET_ACCESS_KEY', 'KUBECONFIG')}\n"
                  "SEEN['path_home'] = str(pathlib.Path.home())\n"
                  "pathlib.Path(__file__).parents[1].joinpath('seen.json').write_text(json.dumps(SEEN))\n")
        for mod, body in {
                "sregym/__init__.py": record,
                "sregym/conductor/__init__.py": "",
                "sregym/conductor/conductor.py": "import json, pathlib\n"
                                                 "class ConductorConfig:\n    def __init__(self, **k): self.k = k\n"
                                                 "class Conductor:\n    def __init__(self, config):\n"
                                                 "        pathlib.Path(__file__).parents[2].joinpath('conductor.json')"
                                                 ".write_text(json.dumps(config.k))\n",
                "sregym/service/__init__.py": "",
                "sregym/service/cluster_state.py": "PROTECTED_NAMESPACES = frozenset({'kube-system'})\n"
                                                   "class ClusterStateManager: pass\n"
                                                   "def _is_chaos_mesh_resource(n): return False\n"
                                                   "def _is_preserved_infra_resource(k, n): return False\n",
                "sregym/service/kubectl.py": "WAIT_FOR_POD_READY_TIMEOUT = 600\n",
                "sregym/paths.py": "CLUSTER_BASELINE_STATE_FILE = 'x'\n"}.items():
            (stub / mod).parent.mkdir(parents=True, exist_ok=True)
            (stub / mod).write_text(body)
        os.environ["AWS_SECRET_ACCESS_KEY"] = "s"
        real_home, real_path_home = os.environ.get("HOME"), Path.home()
        paths = ds.prepare_process_env(self.dir / "batch")
        env = ds.child_env({"KUBECONFIG": str(self.dir / "live-kubeconfig")}, paths)
        with ds.child_sregym(stub, env) as sr:
            reply = sr.call("begin", {"fixture": "p", "override": str(self.dir / "override.yaml")})
        seen = json.loads((stub / "seen.json").read_text())
        self.assertEqual(seen, {"HOME": str(paths["home"]), "SREGYM_CACHE_DIR": str(paths["cache"]),
                                "AWS_EC2_METADATA_DISABLED": "true", "AWS_SECRET_ACCESS_KEY": None,
                                "KUBECONFIG": str(self.dir / "live-kubeconfig"), "path_home": str(paths["home"])})
        self.assertEqual(json.loads((stub / "conductor.json").read_text()), {"deploy_loki": False})
        self.assertFalse(reply["built"])   # the stub conductor has no problems: an error reply, nothing built
        self.assertIn("AttributeError", reply["error"])
        self.assertNotIn("sregym", sys.modules)   # SREGym was never imported in the driver's process
        self.assertEqual(os.environ.get("HOME"), real_home)
        self.assertEqual(Path.home(), real_path_home)
        self.assertNotEqual(Path.home(), paths["home"])


class TestLiveSession(Base):
    def test_each_attempt_enters_live_env_at_2700s_and_a_short_session_is_refused(self):
        w = World(self.dir)
        creds = self.dir / "session"
        admin = write_kubeconfig(self.dir / "admin", exec_user=True)

        def mint(seconds_left):
            exp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + seconds_left))
            creds.write_text(f"[p]\naws_access_key_id = A\naws_secret_access_key = S\n"
                             f"aws_session_token = T\nexpiration = {exp}\n")

        seen = []

        @contextlib.contextmanager
        def recording(kubeconfig, credentials, timeout):
            seen.append(timeout)
            with ds.drive_c1.live_env(kubeconfig, credentials, timeout) as live:
                yield live
        ctx = w.ctx(self.dir / "out", live_env=recording)
        ctx.out.mkdir()
        ctx.admin_kubeconfig, ctx.credentials = admin, str(creds)
        item = {"fixture": "p", "skill": "eks-recon", "arm": "with_skill", "run": 1, "kind": "graded"}
        mint(ds.ATTEMPT_TIMEOUT + 60)   # under 2700 s plus the 120 s margin
        with mock.patch.object(ds.drive_c1.shutil, "which", return_value="/usr/bin/true"):
            first = ds.run_attempt(ctx, fixture("p"), item)
            mint(4 * 3600)               # minted again before the next attempt
            second = ds.run_attempt(ctx, fixture("p"), {**item, "run": 2})
        self.assertEqual(seen, [2700, 2700])
        self.assertEqual(first["status"], "cannot run")
        self.assertIn("admin session", first["reason"])
        self.assertEqual(w.instances, 1)
        self.assertEqual(second["status"], "ran")


class TestPrep(Base):
    def test_prep_skips_loki_mcp_and_proxy_and_overrides_the_prometheus_selector(self):
        w, ctx, summary, recs = self.batch([fixture("p")], [{"fixture": "p", "skill": "eks-recon",
                                                             "arm": "with_skill", "run": 1, "kind": "graded"}])
        for name in ("loki", "mcp_server", "k8s_proxy"):
            self.assertNotIn(name, w.calls)
        self.assertEqual(len(w.prometheus_cfg), 1)
        args = w.prometheus_cfg[0]["extra_args"]
        self.assertIn("-f", args)
        path = Path(args[args.index("-f") + 1].strip("'"))
        values = yaml.safe_load(path.read_text())
        self.assertEqual(sorted(values), sorted(ds.PROMETHEUS_SELECTOR_KEYS))
        for key in ds.PROMETHEUS_SELECTOR_KEYS:
            sel = values[key]["nodeSelector"]
            self.assertIn("node-role.kubernetes.io/control-plane", sel)
            self.assertIsNone(sel["node-role.kubernetes.io/control-plane"])


def aws_provider_blocks(text):
    """The bodies of every `provider "aws" { ... }` block, by brace count."""
    blocks = []
    for m in re.finditer(r'provider\s+"aws"\s*\{', text):
        depth, i = 1, m.end()
        while depth and i < len(text):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        blocks.append(text[m.end():i - 1])
    return blocks


class TestTerraformStatic(unittest.TestCase):
    def setUp(self):
        self.files = sorted(TF_DIR.glob("*.tf"))
        self.text = "\n".join(p.read_text() for p in self.files)
        self.code = "\n".join(line.split("#", 1)[0] for line in self.text.splitlines())

    def test_static_facts(self):
        self.assertEqual({p.name for p in self.files}, {"versions.tf", "main.tf", "variables.tf", "outputs.tf"})
        self.assertEqual(len(re.findall(r'resource\s+"aws_eks_cluster"\s', self.code)), 1)
        groups = re.findall(r'resource\s+"aws_eks_node_group"\s+"[^"]+"\s*\{', self.code)
        self.assertEqual(len(groups), 1)
        self.assertRegex(self.code, r'instance_types\s*=\s*\[\s*"m7i\.2xlarge"\s*\]')
        for key in ("desired_size", "min_size", "max_size"):
            self.assertRegex(self.code, rf'{key}\s*=\s*3\b')
        self.assertNotRegex(self.code, r'\bregion\s*=')
        for m in re.finditer(r'resource\s+"aws_eks_addon"\s+"[^"]+"\s*\{([^}]*)\}', self.code):
            self.assertNotIn("coredns", m.group(1))
        blocks = aws_provider_blocks(self.code)
        for body in blocks:
            for key in ("access_key", "secret_key", "token", "profile", "assume_role",
                        "assume_role_with_web_identity", "shared_config_files", "shared_credentials_files",
                        "endpoints"):
                self.assertNotRegex(body, rf'\b{key}\b')
        self.assertNotIn("bootstrap_self_managed_addons", self.code)


if __name__ == "__main__":
    unittest.main()
