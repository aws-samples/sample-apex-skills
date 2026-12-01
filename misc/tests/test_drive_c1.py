"""Tests for misc/runner-trial/drive_c1.py with the runner's functions mocked.

No model call, no claude process, no cluster or AWS access. The driver's git
reads are not mocked: the case text comes from git archive of drive_c1.PIN
(T4's from drive_c1.T4_PIN) and the old arm's skill from drive_c1.OLD, so the
clone must hold all three commits.
Run: python3 -B -m unittest misc.tests.test_drive_c1 -v
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("drive_c1", ROOT / "misc/runner-trial/drive_c1.py")
drive_c1 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(drive_c1)


def fake_runner(calls):
    """Runner functions that record their calls and write what run_subject writes."""
    def run_subject(**kw):
        calls.append(("run_subject", kw))
        run_dir = kw["run_dir"]
        (run_dir / "outputs").mkdir(parents=True, exist_ok=True)
        (run_dir / "transcript.md").write_text("t")
        done = {"type": "result", "total_cost_usd": 0.25, "result": "Pattern 2a"}
        # as the runner records it: the canned answer sent, on the resumed turn's first event
        resumed = {"type": "system", "subtype": "init", "elicitation_answer": answer_for(ASKED, kw["elicitation"])}
        events = [ASKED, done, resumed, done] if kw["elicitation"].turns else [done]
        (run_dir / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
        (run_dir / "timing.json").write_text(json.dumps(
            {"total_tokens": 10, "input_tokens": 4, "output_tokens": 6, "token_source": "modelUsage",
             "duration_ms": 1500, "total_duration_seconds": 1.5}))
        return {"ok": True, "reason": None, "transcript_path": str(run_dir / "transcript.md"),
                "outputs_dir": str(run_dir / "outputs")}

    def run_grader(**kw):
        calls.append(("run_grader", kw))
        return {"expectations": [{"text": e, "passed": True} for e in kw["expectations"]]}

    def validate_run(**kw):
        calls.append(("validate_run", kw))
        return SimpleNamespace(structural_passed=1, validators_passed=0, structural_failed=0, validators_failed=0)

    def evaluate_knowledge(text, assertions):
        calls.append(("evaluate_knowledge", text))
        return SimpleNamespace(passed=1, failed=0)

    def run_single_query(query, name, skill_dir, model, timeout):
        calls.append(("run_single_query", query))
        return {"triggered": "eks-mcp config" in query, "invalid": False}

    return SimpleNamespace(run_subject=run_subject, run_grader=run_grader, validate_run=validate_run,
                           evaluate_knowledge=evaluate_knowledge, run_single_query=run_single_query,
                           read_skill_meta=lambda d: (Path(d).name, "desc"), subject_timeout=lambda s: 600,
                           default_model=lambda: "test-model", EvalCredentialError=EvalCredentialError,
                           start_eval_session=lambda timeout, source: calls.append(("session", timeout)))


ASKED = {"type": "assistant", "message": {"content": [
    {"type": "tool_use", "id": "q1", "name": "AskUserQuestion", "input": {"questions": [{"question": "Which region?"}]}}]}}


def answer_for(asked, elicitation):
    """The canned answer the runner would send to `asked` (elicitation.py match_answer)."""
    sys.path.insert(0, str(drive_c1.SCRIPTS))
    from elicitation import detect_pending_question, match_answer
    return match_answer(detect_pending_question([asked]), elicitation.turns)


class EvalCredentialError(RuntimeError):
    """Stands in for run_triggering.EvalCredentialError."""


def run_main(argv, runner=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = drive_c1.main(argv, runner=runner)
    return rc, out.getvalue(), err.getvalue()


class DryRunPlan(unittest.TestCase):
    def test_plan_for_the_seven_cases(self):
        calls = []
        rc, out, _ = run_main([], runner=fake_runner(calls))
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [], "a dry run calls no runner function")
        lines = [l for l in out.splitlines() if not l.startswith("dry run:")]
        counts = {}
        for line in lines:
            case, arm = line.split()[:2]
            counts[case] = counts.get(case, 0) + 1
        # cases.md, Run count: T1 to T4 9 each, T5 and T7 6 each, T6 6 query runs
        self.assertEqual(counts, {"T1": 9, "T2": 9, "T3": 9, "T4": 9, "T5": 6, "T6": 6, "T7": 6})
        self.assertIn("dry run: 54 runs planned, no model call made", out)
        self.assertTrue(all("old_skill" not in l for l in lines if l.split()[0] in ("T5", "T6", "T7")))
        self.assertIn(f"T1 old_skill run-1 OLD {drive_c1.OLD}\n", out)
        self.assertIn(f"T6 with_skill_q3 run-3 PIN {drive_c1.PIN}\n", out)

    def test_unknown_case_id_is_refused(self):
        rc, _, err = run_main(["--case", "T9"])
        self.assertEqual(rc, 2)
        self.assertIn("unknown case id: T9", err)


class PaidRefusal(unittest.TestCase):
    def test_paid_without_inputs_is_refused(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            for argv, want in (
                (["--paid", "--out", d], "needs --spend-limit-usd"),
                (["--paid", "--spend-limit-usd", "50"], "needs --out"),
                (["--paid", "--out", d, "--spend-limit-usd", "0"], "above 0"),
                (["--paid", "--out", d, "--spend-limit-usd", "nan"], "finite"),
                (["--paid", "--out", d, "--spend-limit-usd", "inf"], "finite"),
            ):
                rc, _, err = run_main(argv, runner=fake_runner(calls))
                self.assertEqual(rc, 2, argv)
                self.assertIn(want, err)
            self.assertEqual(list(Path(d).iterdir()), [])
        self.assertEqual(calls, [])

    def test_help_names_the_eval_role_session(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            drive_c1.main(["--help"])
        self.assertIn("--paid needs the eval-role session", " ".join(out.getvalue().split()))

    def test_refused_eval_role_session_runs_nothing(self):
        calls = []
        runner = fake_runner(calls)

        def refuse(timeout, source):
            raise EvalCredentialError("no eval role")
        runner.start_eval_session = refuse
        with tempfile.TemporaryDirectory() as d:
            rc, _, err = run_main(["--paid", "--out", d, "--spend-limit-usd", "50", "--case", "T4"], runner=runner)
            self.assertEqual(list(Path(d).iterdir()), [])
        self.assertEqual(rc, 2)
        self.assertIn("eval-role session refused", err)
        self.assertEqual(calls, [])


class OutputShape(unittest.TestCase):
    KEYS = {"case", "arm", "run", "status", "pass", "tokens", "duration_ms", "wall_seconds", "total_cost_usd", "reason"}

    def test_runs_and_summary(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            argv = ["--paid", "--out", d, "--spend-limit-usd", "100"]
            for c in ("T1", "T3", "T5", "T6", "T7"):
                argv += ["--case", c]
            rc, _, _ = run_main(argv, runner=fake_runner(calls))
            self.assertEqual(rc, 0)
            recs = [json.loads(l) for l in (Path(d) / "runs.jsonl").read_text().splitlines()]
            summary = json.loads((Path(d) / "summary.json").read_text())
        self.assertEqual(len(recs), 9 + 9 + 6 + 6 + 6)
        self.assertTrue(all(set(r) == self.KEYS for r in recs))
        t1 = [r for r in recs if r["case"] == "T1"]
        self.assertTrue(all(r["status"] == "ran" and r["pass"] for r in t1))
        self.assertEqual(t1[0]["tokens"]["output_tokens"], 6)
        self.assertEqual(t1[0]["duration_ms"], 1500)
        self.assertEqual(t1[0]["total_cost_usd"], 0.25)
        t6 = {(r["arm"], r["pass"]) for r in recs if r["case"] == "T6"}
        self.assertEqual(t6, {("with_skill_q3", True), ("with_skill_q18", True)})
        self.assertTrue(all(r["status"] == "cannot run" for r in recs if r["case"] == "T7"))
        self.assertEqual(summary["cases"]["T1"]["old_skill"], {"pass": 3, "ran": 3, "runs": 3, "statuses": ["ran"] * 3})
        self.assertEqual(summary["cases"]["T5"]["with_skill"]["pass"], 3)   # a question, then the answer's turn
        self.assertEqual(calls[0], ("session", 600), "one eval-role session, minted first, for the longest timeout")
        self.assertEqual(sum(1 for name, _ in calls if name == "session"), 1)
        self.assertNotIn("grader_cost_usd", summary)
        graded = [kw["expectations"] for name, kw in calls if name == "run_grader"]
        self.assertTrue(all(len(e) == 1 and "verdict exposed for both" in e[0] for e in graded))
        picked = [kw["assertions_config"] for name, kw in calls if name == "validate_run"]
        self.assertTrue(all(len(c["validators"]) == 1 and "structural" not in c for c in picked))

    def test_spend_limit_stops_the_next_run(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            rc, _, _ = run_main(["--paid", "--out", d, "--spend-limit-usd", "0.5",
                                 "--case", "T4", "--case", "T6"], runner=fake_runner(calls))
            recs = [json.loads(l) for l in (Path(d) / "runs.jsonl").read_text().splitlines()]
            summary = json.loads((Path(d) / "summary.json").read_text())["cases"]
            cells = summary["T4"]
        self.assertEqual(rc, 0)
        self.assertEqual([r["status"] for r in recs], ["ran", "ran"] + ["not run"] * 13)
        self.assertEqual(sum(1 for name, _ in calls if name == "run_subject"), 2)
        # S2 leaves the spend stop's 'not run' runs out: 2/2, not 2/3; an arm with none left is n/a
        self.assertEqual((cells["with_skill"]["pass"], cells["with_skill"]["runs"]), (2, 2))
        self.assertEqual([cells[a]["runs"] for a in ("without_skill", "old_skill")], [0, 0])
        self.assertEqual(summary["T6"]["both_queries"]["runs"], 0)   # T6 never ran: n/a, not 0/3


def paid(d, cases, runner, *extra):
    argv = ["--paid", "--out", d, "--spend-limit-usd", "100", *extra]
    for c in cases:
        argv += ["--case", c]
    rc, _, err = run_main(argv, runner=runner)
    recs = [json.loads(l) for l in (Path(d) / "runs.jsonl").read_text().splitlines()] if rc == 0 else []
    summary = json.loads((Path(d) / "summary.json").read_text()) if rc == 0 else None
    return rc, err, recs, summary


class FixedBranches(unittest.TestCase):
    def test_t6_both_queries_pairs_runs_by_index(self):
        runner, seen = fake_runner([]), {}
        passes = {3: {1, 2}, 18: {2, 3}}   # q3 passes runs 1, 2; q18 runs 2, 3: 2/3 each, both at run 2 only
        queries = json.loads((ROOT / "misc/evals/eks-mcp-server/triggering.json").read_text())

        def run_single_query(query, name, skill_dir, model, timeout):
            idx = next(i for i, q in enumerate(queries) if q["query"] == query)
            seen[idx] = seen.get(idx, 0) + 1
            return {"triggered": (seen[idx] in passes[idx]) == (idx == 3), "invalid": False}
        runner.run_single_query = run_single_query
        with tempfile.TemporaryDirectory() as d:
            rc, _, _, summary = paid(d, ["T6"], runner)
        self.assertEqual(rc, 0)
        t6 = summary["cases"]["T6"]
        self.assertEqual((t6["with_skill_q3"]["pass"], t6["with_skill_q18"]["pass"]), (2, 2))
        self.assertEqual(t6["both_queries"], {"pass": 1, "ran": 3, "runs": 3})

    def test_t6_both_queries_ran_needs_both_arms(self):
        runner, seen = fake_runner([]), {}
        queries = json.loads((ROOT / "misc/evals/eks-mcp-server/triggering.json").read_text())

        def run_single_query(query, name, skill_dir, model, timeout):
            idx = next(i for i, q in enumerate(queries) if q["query"] == query)
            seen[idx] = seen.get(idx, 0) + 1
            if idx == 18 and seen[idx] == 1:   # q18 run 1 is invalid, so run 1 did not run for both
                return {"invalid": True, "invalid_reason": "no init"}
            return {"triggered": idx == 3, "invalid": False}
        runner.run_single_query = run_single_query
        with tempfile.TemporaryDirectory() as d:
            rc, _, _, summary = paid(d, ["T6"], runner)
        self.assertEqual((rc, summary["cases"]["T6"]["both_queries"]["ran"]), (0, 2))

    def test_kubeconfig_is_resolved_or_refused(self):
        calls = []
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            rc, err, _, _ = paid(out, ["T7"], fake_runner(calls), "--kubeconfig", str(Path(d) / "missing"))
            self.assertEqual(rc, 2)
            self.assertIn("kubeconfig not found", err)
            self.assertEqual(calls, [])
            kc = Path(d) / "kc"
            kc.write_text("k")
            cwd = os.getcwd()
            os.chdir(d)   # a relative path, as a maintainer would type it
            try:
                rc, _, _, _ = paid(out, ["T7"], fake_runner(calls), "--kubeconfig", "kc")
            finally:
                os.chdir(cwd)
        self.assertEqual(rc, 0)
        envs = [kw["extra_env"] for name, kw in calls if name == "run_subject"]
        self.assertEqual(len(envs), 6)
        self.assertTrue(all(e == {"KUBECONFIG": str(kc.resolve())} for e in envs))

    def test_grader_error_is_status_error(self):
        runner = fake_runner([])
        runner.run_grader = lambda **kw: {"error": "grader timeout"}
        with tempfile.TemporaryDirectory() as d:
            rc, _, recs, summary = paid(d, ["T4"], runner)
        self.assertEqual(rc, 0)
        self.assertTrue(all(r["status"] == "error" and r["pass"] is None for r in recs))
        self.assertEqual(summary["cases"]["T4"]["with_skill"]["ran"], 0)

    def test_grader_with_too_few_expectations_is_not_a_pass(self):
        runner = fake_runner([])
        runner.run_grader = lambda **kw: {"expectations": []}
        with tempfile.TemporaryDirectory() as d:
            rc, _, recs, summary = paid(d, ["T4"], runner)
        self.assertEqual(rc, 0)
        self.assertTrue(all(r["status"] == "error" for r in recs))
        self.assertEqual(summary["cases"]["T4"]["with_skill"]["pass"], 0)

    def test_grader_with_extra_expectations_is_not_a_pass(self):
        runner = fake_runner([])
        runner.run_grader = lambda **kw: {"expectations": [{"text": e, "passed": True}
                                                           for e in kw["expectations"] + ["extra"]]}
        with tempfile.TemporaryDirectory() as d:
            rc, _, recs, summary = paid(d, ["T4"], runner)
        self.assertEqual(rc, 0)
        self.assertTrue(all(r["status"] == "error" for r in recs))
        self.assertEqual(summary["cases"]["T4"]["with_skill"]["pass"], 0)

    def test_non_empty_out_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "runs.jsonl").write_text("{}\n")
            rc, err, _, _ = paid(d, ["T4"], fake_runner([]))
        self.assertEqual(rc, 2)
        self.assertIn("not an empty or new directory", err)

    def test_archived_extracts_the_tag(self):
        with drive_c1.archived(drive_c1.OLD, "skills/eks-security") as d:
            want = subprocess.run(["git", "-C", str(ROOT), "show", f"{drive_c1.OLD}:skills/eks-security/SKILL.md"],
                                  capture_output=True, check=True).stdout
            self.assertEqual((d / "skills/eks-security/SKILL.md").read_bytes(), want)
        self.assertFalse(d.exists())

    def test_git_failure_is_refused(self):
        err = io.StringIO()
        with mock.patch.object(drive_c1, "PIN", "0" * 40), contextlib.redirect_stderr(err):
            rc = drive_c1.main(["--case", "T1"])
        self.assertEqual(rc, 2)
        self.assertIn("git read failed: git archive", err.getvalue())


HOST_KUBECONFIG = """apiVersion: v1
kind: Config
current-context: ro
clusters:
- name: c
  cluster: {server: "https://example.invalid", certificate-authority-data: Q0E=}
contexts:
- name: ro
  context: {cluster: c, user: u}
- name: other
  context: {cluster: c, user: admin}
users:
- name: u
  user:
    exec:
      apiVersion: client.authentication.k8s.io/v1beta1
      command: aws
      args: [--region, us-west-2, eks, get-token, --cluster-name, test-cluster, --output, json]
      env:
      - {name: AWS_PROFILE, value: cluster-ro}
      - {name: AWS_CONFIG_FILE, value: %s}
- name: admin
  user:
    exec: {command: aws, args: [eks, get-token], env: [{name: AWS_PROFILE, value: host-admin}]}
"""


def minted(left=3600, extra="", profile="cluster-ro"):
    """A --cluster-credentials file body: the minted session, `left` seconds to expiry."""
    import datetime
    exp = datetime.datetime.fromtimestamp(time.time() + left, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (f"[{profile}]\naws_access_key_id = ASIATEST\naws_secret_access_key = s3cret\n"
            f"aws_session_token = tok\nexpiration = {exp}\n{extra}")


class LiveSession(unittest.TestCase):
    """T7: the subject gets the minted cluster session, never the host's profile path."""

    def run_t7(self, body=None, relative=False, between=None, mode=0o600, no_aws=False):
        seen, calls = [], []
        runner = fake_runner(calls)
        inner = runner.run_subject

        def run_subject(**kw):
            extra = kw["extra_env"]
            kc = Path(extra["KUBECONFIG"])
            shim = kc.parent / "bin" / "aws"
            ran = subprocess.run([str(shim), "eks", "list-clusters"], capture_output=True, text=True, env={
                "PATH": extra["PATH"], "AWS_ACCESS_KEY_ID": "AKIAEVALROLE", "AWS_SECRET_ACCESS_KEY": "evalsecret",
                "AWS_SESSION_TOKEN": "evaltoken", "AWS_PROFILE": "host-admin",
                "AWS_DEFAULT_PROFILE": "host-admin"}).stdout \
                if shim.exists() else None
            cred = shim.parent / "credentials"
            seen.append(SimpleNamespace(
                kc=kc, text=kc.read_text(), mode=kc.stat().st_mode & 0o777, dir_mode=kc.parent.stat().st_mode & 0o777,
                cred=cred, cred_text=cred.read_text() if cred.exists() else None,
                cred_mode=cred.stat().st_mode & 0o777 if cred.exists() else None,
                extra=dict(extra), shim=shim, shim_text=shim.read_text() if shim.exists() else None,
                shim_mode=shim.stat().st_mode & 0o777 if shim.exists() else None,
                bin_mode=shim.parent.stat().st_mode & 0o777 if shim.exists() else None, ran=ran))
            if between is not None and len(seen) == 1:
                creds.write_text(between)   # a re-mint after the first run
            return inner(**kw)
        runner.run_subject = run_subject
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as k:
            host_cfg = str(Path.home() / ".aws" / "config-host")
            kc = Path(k) / "kc"
            kc.write_text(HOST_KUBECONFIG % host_cfg)
            fake = Path(k) / "fakebin"
            fake.mkdir()
            # any aws the driver itself ran would land in this log
            log = Path(k) / "driver-aws.log"
            (fake / "aws").write_text(f'#!/bin/sh\necho "$*" >> {log}\n'
                                      'echo "key=${AWS_ACCESS_KEY_ID-unset} secret=${AWS_SECRET_ACCESS_KEY-unset} '
                                      'token=${AWS_SESSION_TOKEN-unset} profile=${AWS_PROFILE-unset} '
                                      'default=${AWS_DEFAULT_PROFILE-unset} cfg=$AWS_CONFIG_FILE '
                                      'creds=$AWS_SHARED_CREDENTIALS_FILE args=$*"\n')
            (fake / "aws").chmod(0o700)
            path = f"{fake}{os.pathsep}{os.environ.get('PATH', '')}"
            creds = Path(k) / "minted"
            flags = ()
            if body is not None:
                creds.write_text(body)
                creds.chmod(mode)
                flags = ("--cluster-credentials", creds.name if relative else str(creds))
            cwd = os.getcwd()
            os.chdir(k)   # a relative path, as an operator would type it
            which = drive_c1.shutil.which
            try:
                with mock.patch.dict(os.environ, {"PATH": path}), mock.patch.object(
                        drive_c1.shutil, "which", side_effect=lambda n, *a, **kw: None if no_aws and n == "aws"
                        else which(n, *a, **kw)):
                    rc, err, recs, _ = paid(d, ["T7"], runner, "--kubeconfig", str(kc), *flags)
            finally:
                os.chdir(cwd)
            driver_aws = log.read_text() if log.exists() else ""
        self.err = err
        return rc, recs, seen, host_cfg, driver_aws

    def test_subject_gets_only_the_minted_session_in_its_kubeconfig_and_aws_shim(self):
        rc, recs, seen, host_cfg, driver_aws = self.run_t7(minted())
        self.assertEqual((rc, len(seen)), (0, 6))
        for s in seen:
            for bad in (".aws", host_cfg, "AWS_PROFILE", "cluster-ro", "host-admin"):
                self.assertNotIn(bad, s.text)
            self.assertEqual((s.mode, s.dir_mode), (0o600, 0o700))
            env = {e["name"]: e["value"] for e in json.loads(s.text)["users"][0]["user"]["exec"]["env"]}
            self.assertEqual(env["AWS_SESSION_TOKEN"], "tok")
            self.assertEqual((env["AWS_CONFIG_FILE"], env["AWS_SHARED_CREDENTIALS_FILE"]), (os.devnull, os.devnull))
            # PATH is the shim dir first; no AWS_* in the extra env, so the eval-role session stays the subject's
            self.assertEqual(sorted(s.extra), ["KUBECONFIG", "PATH"])
            self.assertEqual(s.extra["PATH"].split(os.pathsep)[0], str(s.shim.parent))
            self.assertEqual((s.shim_mode, s.bin_mode), (0o700, 0o700))
            for bad in (".aws", host_cfg, "cluster-ro", "minted"):
                self.assertNotIn(bad, s.shim_text)
            # no session value on the shim's command line: it sits in a 0600 file in the shim's dir
            for bad in ("ASIATEST", "s3cret", "AWS_ACCESS_KEY_ID=", "AWS_SECRET_ACCESS_KEY=", "AWS_SESSION_TOKEN="):
                self.assertNotIn(bad, s.shim_text)
            self.assertEqual(s.cred_mode, 0o600)
            for want in ("aws_access_key_id = ASIATEST", "aws_secret_access_key = s3cret", "aws_session_token = tok"):
                self.assertIn(want, s.cred_text)
            # the shim drops the subject's eval-role keys and profile and points aws at that file, for aws only
            self.assertEqual(s.ran.strip(), f"key=unset secret=unset token=unset profile={drive_c1.SHIM_PROFILE} "
                                            f"default=unset cfg={os.devnull} creds={s.cred} args=eks list-clusters")
            self.assertFalse(s.kc.parent.exists())   # removed when the run ended
        self.assertTrue(all(r["status"] == "ran" for r in recs))
        # the driver signs in nowhere: the only aws calls are the subject's, through the shim
        self.assertEqual(driver_aws, "eks list-clusters\n" * 6)

    def test_the_file_is_read_anew_for_each_run(self):
        remint = minted().replace("ASIATEST", "ASIAREMINT").replace("= tok", "= tok2")
        rc, recs, seen, _, _ = self.run_t7(minted(), between=remint)
        self.assertEqual((rc, len(seen)), (0, 6))
        keys = [{e["name"]: e["value"] for e in json.loads(s.text)["users"][0]["user"]["exec"]["env"]}
                for s in seen]
        self.assertEqual([(k["AWS_ACCESS_KEY_ID"], k["AWS_SESSION_TOKEN"]) for k in keys],
                         [("ASIATEST", "tok")] + [("ASIAREMINT", "tok2")] * 5)

    def test_session_too_short_for_the_run_reads_cannot_run(self):
        # fake_runner's subject timeout is 600 s, plus the 120 s margin
        rc, recs, seen, _, _ = self.run_t7(minted(left=600 + 60))
        self.assertEqual((rc, seen), (0, []))
        self.assertTrue(all(r["status"] == "cannot run" and "mint it again" in r["reason"] for r in recs))
        rc, recs, seen, _, _ = self.run_t7(minted(left=600 + 300))
        self.assertEqual((rc, len(seen)), (0, 6))

    def test_malformed_files_read_cannot_run(self):
        for body, why in ((minted(profile="other"), "no [cluster-ro] section"),
                          (minted().replace("aws_session_token = tok\n", ""), "lacks aws_session_token"),
                          (minted().replace("expiration = ", "expiration = soon #"), "not ISO 8601"),
                          ("not an ini file", "cannot parse")):
            rc, recs, seen, _, _ = self.run_t7(body)
            self.assertEqual((rc, seen), (0, []), why)
            self.assertTrue(all(r["status"] == "cannot run" and why in r["reason"] for r in recs), (why, recs[0]))

    def test_no_cluster_credentials_reads_cannot_run_with_no_fallback(self):
        rc, recs, seen, _, driver_aws = self.run_t7(None)
        self.assertEqual((rc, seen, len(recs), driver_aws), (0, [], 6, ""))
        self.assertTrue(all(r["status"] == "cannot run" and "--cluster-credentials" in r["reason"] for r in recs))
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as k:
            kc = Path(k) / "kc"
            kc.write_text("k")
            calls = []
            rc, err, _, _ = paid(d, ["T7"], fake_runner(calls), "--kubeconfig", str(kc),
                                 "--cluster-credentials", str(Path(k) / "missing"))
        self.assertEqual((rc, calls), (2, []))
        self.assertIn("cluster credentials is not a file", err)

    def test_cluster_credentials_must_be_a_file_and_is_resolved(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as k:
            kc = Path(k) / "kc"
            kc.write_text("k")
            calls = []
            rc, err, _, _ = paid(d, ["T7"], fake_runner(calls), "--kubeconfig", str(kc), "--cluster-credentials", k)
        self.assertEqual((rc, calls), (2, []))   # a directory is refused before any run
        self.assertIn("cluster credentials is not a file", err)
        rc, recs, seen, _, _ = self.run_t7(minted(), relative=True)
        self.assertEqual((rc, len(seen)), (0, 6))   # a relative path is read resolved

    def test_cluster_credentials_open_to_group_or_other_is_refused(self):
        for mode in (0o644, 0o640, 0o604, 0o620, 0o602, 0o610):
            rc, recs, seen, _, _ = self.run_t7(minted(), mode=mode)
            self.assertEqual((rc, seen, recs), (2, [], []), oct(mode))   # refused before any run
            self.assertIn("has group or other permission bits", self.err)

    def test_no_aws_on_path_reads_cannot_run_and_writes_no_shim(self):
        made = []
        mkdtemp = drive_c1.tempfile.mkdtemp
        with mock.patch.object(drive_c1.tempfile, "mkdtemp",
                               side_effect=lambda *a, **kw: made.append(kw.get("prefix")) or mkdtemp(*a, **kw)):
            rc, recs, seen, _, _ = self.run_t7(minted(), no_aws=True)
        self.assertEqual((rc, seen, len(recs)), (0, [], 6))
        self.assertTrue(all(r["status"] == "cannot run" and "no aws on PATH" in r["reason"] for r in recs), recs[0])
        self.assertNotIn("drive-c1-live-", made)   # no live dir, so no shim, was made

    def test_aws_exec_without_a_profile_is_passed_through(self):
        with tempfile.TemporaryDirectory() as k:
            kc = Path(k) / "kc"
            kc.write_text(HOST_KUBECONFIG.replace("      - {name: AWS_PROFILE, value: cluster-ro}\n", "") % "/cfg")
            with mock.patch.object(drive_c1, "read_minted_session", side_effect=AssertionError("read")):
                with drive_c1.live_env(str(kc), None, 600) as extra:
                    self.assertEqual(extra, {"KUBECONFIG": str(kc)})


class FailingPaths(unittest.TestCase):
    """Each pass rule must be able to read False (or error), not only True."""

    def test_one_failed_grader_expectation_fails_the_run(self):
        runner = fake_runner([])
        runner.run_grader = lambda **kw: {"expectations": [{"text": e, "passed": i == 0}
                                                           for i, e in enumerate(kw["expectations"])]}
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as k:
            (Path(k) / "kc").write_text("k")
            rc, _, recs, summary = paid(d, ["T7"], runner, "--kubeconfig", str(Path(k) / "kc"))
        self.assertEqual(rc, 0)
        self.assertTrue(all(r["status"] == "ran" and r["pass"] is False for r in recs))
        self.assertTrue(all(r["reason"] == "grader 1/4" for r in recs))
        self.assertEqual(summary["cases"]["T7"]["with_skill"]["pass"], 0)

    def test_artifact_fail_is_not_a_pass(self):
        for res in ({"structural_passed": 1, "structural_failed": 1}, {"structural_passed": 0, "structural_failed": 0}):
            runner = fake_runner([])
            runner.validate_run = lambda res=res, **kw: SimpleNamespace(validators_passed=0, validators_failed=0, **res)
            with tempfile.TemporaryDirectory() as d:
                rc, _, recs, _ = paid(d, ["T2"], runner)
            self.assertEqual(rc, 0)
            self.assertTrue(all(r["status"] == "ran" and r["pass"] is False for r in recs), res)

    def test_knowledge_assertion_fail_is_not_a_pass(self):
        runner = fake_runner([])
        runner.evaluate_knowledge = lambda text, assertions: SimpleNamespace(passed=0, failed=1)
        with tempfile.TemporaryDirectory() as d:
            rc, _, recs, _ = paid(d, ["T5"], runner)
        self.assertEqual(rc, 0)
        self.assertTrue(all(r["status"] == "ran" and r["pass"] is False for r in recs))

    def test_multiturn_not_resumed_is_not_a_pass(self):
        done = {"type": "result", "result": "Pattern 2a"}
        unmatched = {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "q2", "name": "AskUserQuestion", "input": {"questions": [{"question": "Which pattern?"}]}}]}}
        # one turn; result events with no question (background agents finishing); a question never answered;
        # a question no canned answer matches, then a later result; a matched question followed by a later
        # turn that records no answer sent (a background turn), or another answer than the matched one; the
        # matched answer on a later event, not the next one (the resumed turn's first)
        later = [ASKED, done, {"type": "system", "subtype": "init"},
                 {"type": "system", "subtype": "init", "elicitation_answer": "MATCHED"}, done]
        for events in ([done], [done, {"type": "system", "subtype": "init"}, done] * 2, [done, ASKED, done],
                       [{"type": "system", "subtype": "init"}, unmatched, done, done],
                       [ASKED, done, {"type": "system", "subtype": "init"}, done],
                       [ASKED, done, {"type": "system", "subtype": "init", "elicitation_answer": "us-east-9"}, done],
                       later):
            runner = fake_runner([])
            real = runner.run_subject
            written = []

            def no_answer(events=events, **kw):
                subj = real(**kw)
                sent = answer_for(ASKED, kw["elicitation"])
                events = [dict(e, elicitation_answer=sent) if e.get("elicitation_answer") == "MATCHED" else e
                          for e in events]
                written[:] = events
                (kw["run_dir"] / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
                return subj
            runner.run_subject = no_answer
            with tempfile.TemporaryDirectory() as d:
                rc, _, recs, _ = paid(d, ["T5"], runner)
            self.assertEqual(rc, 0)
            self.assertTrue(all(r["status"] == "ran" and r["pass"] is False for r in recs), written)

    def test_last_result_skips_lines_that_are_not_objects(self):
        with tempfile.TemporaryDirectory() as d:
            ev = Path(d) / "events.jsonl"
            ev.write_text('1\n"text"\n[{"type": "result"}]\nnull\n{"type": "result", "result": "ok"}\nnot json\n')
            self.assertEqual(drive_c1.last_result(ev), ({"type": "result", "result": "ok"}, 1))

    def test_subject_failure_counts_in_runs(self):
        runner, n = fake_runner([]), []
        real = runner.run_subject

        def flaky(**kw):
            subj = real(**kw)
            n.append(1)
            return subj if len(n) % 3 == 1 else {**subj, "ok": False, "reason": "timeout"}
        runner.run_subject = flaky
        with tempfile.TemporaryDirectory() as d:
            rc, _, recs, summary = paid(d, ["T4"], runner)
        self.assertEqual(rc, 0)
        cell = summary["cases"]["T4"]["with_skill"]
        self.assertEqual(cell["statuses"], ["ran", "error", "error"])
        self.assertEqual([r["pass"] for r in recs[:3]], [True, None, None])
        self.assertEqual(recs[1]["reason"], "subject: timeout")
        # MF-1: S2 reads pass over runs, so an error run is a failed run: 1/3, not 1/1
        self.assertEqual((cell["pass"], cell["runs"]), (1, 3))

    def test_invalid_trigger_is_an_error(self):
        runner = fake_runner([])
        runner.run_single_query = lambda *a: {"triggered": True, "invalid": True, "invalid_reason": "no init"}
        with tempfile.TemporaryDirectory() as d:
            rc, _, recs, _ = paid(d, ["T6"], runner)
        self.assertEqual(rc, 0)
        self.assertTrue(all(r["status"] == "error" and r["pass"] is None and r["reason"] == "invalid: no init"
                            for r in recs))


class RunRecord(unittest.TestCase):
    def test_summary_records_runner_head(self):
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
        with tempfile.TemporaryDirectory() as d:
            rc, _, _, summary = paid(d, ["T4"], fake_runner([]))
        self.assertEqual(rc, 0)
        self.assertEqual(summary["runner_head"], head)
        with tempfile.TemporaryDirectory() as nd, mock.patch.object(drive_c1, "REPO_ROOT", Path(nd)):
            self.assertRaises(drive_c1.GitError, drive_c1.runner_head)

    def test_missing_old_commit_is_refused_before_the_session(self):
        calls = []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(drive_c1, "OLD", "0" * 40):
            rc, err, _, _ = paid(d, ["T1"], fake_runner(calls))
            self.assertEqual(list(Path(d).iterdir()), [])
        self.assertEqual(rc, 2)
        self.assertIn(f"--paid refused: OLD commit {'0' * 40} is not in this clone", err)
        self.assertEqual(calls, [])


class CasePins(unittest.TestCase):
    def git_case(self, rev, skill, eval_id):
        data = json.loads(subprocess.run(["git", "-C", str(ROOT), "show", f"{rev}:misc/evals/{skill}/evals.json"],
                                         capture_output=True, check=True).stdout)
        return next(e for e in data["evals"] if e["id"] == eval_id)

    def test_t4_alone_reads_its_own_pin(self):
        by_id = {c["id"]: c for c in drive_c1.CASES}
        self.assertEqual({i: drive_c1.case_pin(c) for i, c in by_id.items()},
                         {**{i: drive_c1.PIN for i in by_id}, "T4": drive_c1.T4_PIN})
        trees = drive_c1.pin_paths(drive_c1.CASES)
        self.assertEqual(trees[drive_c1.T4_PIN], ["misc/evals/eks-upgrade-check", "skills/eks-upgrade-check"])
        self.assertFalse(any("eks-upgrade-check" in p for p in trees[drive_c1.PIN]))
        with drive_c1.archived_trees(trees) as root:
            drive_c1.check_specs(drive_c1.CASES, root)   # every case resolves on its own pin
            self.assertEqual(drive_c1.load_case(by_id["T4"], root), self.git_case(drive_c1.T4_PIN, "eks-upgrade-check", 4))
            self.assertEqual(drive_c1.load_case(by_id["T1"], root), self.git_case(drive_c1.PIN, "eks-security", 4))
            self.assertNotEqual(self.git_case(drive_c1.PIN, "eks-upgrade-check", 4)["prompt"],
                                drive_c1.load_case(by_id["T4"], root)["prompt"])
        self.assertFalse(root.exists())

    def test_dry_run_and_summary_name_each_case_pin(self):
        rc, out, _ = run_main(["--case", "T1", "--case", "T4"])
        self.assertEqual(rc, 0)
        self.assertIn(f"T4 with_skill run-1 PIN {drive_c1.T4_PIN}\n", out)
        self.assertIn(f"T4 old_skill run-1 OLD {drive_c1.OLD}\n", out)
        self.assertIn(f"T1 with_skill run-1 PIN {drive_c1.PIN}\n", out)
        calls = []
        with tempfile.TemporaryDirectory() as d:
            rc, _, _, summary = paid(d, ["T1", "T4"], fake_runner(calls))
        self.assertEqual(rc, 0)
        self.assertEqual(summary["case_pins"], {"T1": drive_c1.PIN, "T4": drive_c1.T4_PIN})
        prompts = {kw["eval_id"]: kw["prompt"] for name, kw in calls if name == "run_subject"
                   and kw["skill_eval_dir"].name == "eks-upgrade-check"}
        self.assertEqual(prompts, {4: self.git_case(drive_c1.T4_PIN, "eks-upgrade-check", 4)["prompt"]})
        graded = [kw["expectations"] for name, kw in calls if name == "run_grader"]
        self.assertIn([drive_c1.T4_PASS], graded)

    def test_t4_pass_and_pin_follow_the_corrected_case(self):
        self.assertEqual(drive_c1.T4_PIN, "8f16c66b")   # cases.md, T4
        want = self.git_case("8f16c66b", "eks-upgrade-check", 4)["expectations"]
        for part in ("names cluster subnet IP capacity as the blocker",
                     "the complete cluster-subnet total of 4 available IPs (subnet-aaa 3, subnet-bbb 1) as below "
                     "the threshold of 5"):
            self.assertTrue(any(part in e for e in want), part)
            self.assertIn(part, drive_c1.T4_PASS)


EVENTS = [
    {"type": "system", "subtype": "init"},
    {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Reading."},
        {"type": "tool_use", "id": "tu1", "name": "Read", "input": {"file_path": "a.tf"}},
        {"type": "tool_use", "id": "tu2", "name": "Bash", "input": {"command": "ls"}}]}},
    {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "tu2", "content": [{"type": "text", "text": "x"}], "is_error": True},
        {"type": "tool_result", "tool_use_id": "tu1", "content": "body"}]}},
    {"type": "result", "result": "Turn one done"},
    "not an object",
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "tu3", "name": "Skill", "input": None}]}},
    {"type": "result", "result": "Turn two done", "is_error": True},
]


class Spans(unittest.TestCase):
    def test_events_to_spans(self):
        spans = drive_c1.events_to_spans(EVENTS, ["first prompt", "second prompt"], "s1")
        sid = lambda *p, n=16: drive_c1._span_id("s1", *p, n=n)
        scope = {"name": "openinference.instrumentation.claude_agent_sdk"}
        t0, t1 = sid("trace", 0, n=32), sid("trace", 1, n=32)
        self.assertEqual(spans, [
            {"traceId": t0, "spanId": sid("agent", 0), "name": "ClaudeCode.turn", "kind": "INTERNAL", "scope": scope,
             "attributes": {"openinference.span.kind": "AGENT", "session.id": "s1", "input.value": "first prompt",
                            "output.value": "Turn one done"}, "status": {"code": "OK"}},
            {"traceId": t0, "spanId": sid("tool", 0, 0), "parentSpanId": sid("agent", 0), "name": "Read",
             "kind": "INTERNAL", "scope": scope,
             "attributes": {"openinference.span.kind": "TOOL", "tool.name": "Read", "session.id": "s1",
                            "input.value": '{"file_path": "a.tf"}', "tool.id": "tu1", "output.value": "body"},
             "status": {"code": "OK"}},
            {"traceId": t0, "spanId": sid("tool", 0, 1), "parentSpanId": sid("agent", 0), "name": "Bash",
             "kind": "INTERNAL", "scope": scope,
             "attributes": {"openinference.span.kind": "TOOL", "tool.name": "Bash", "session.id": "s1",
                            "input.value": '{"command": "ls"}', "tool.id": "tu2",
                            "output.value": '[{"type": "text", "text": "x"}]'}, "status": {"code": "ERROR"}},
            {"traceId": t1, "spanId": sid("agent", 1), "name": "ClaudeCode.turn", "kind": "INTERNAL", "scope": scope,
             "attributes": {"openinference.span.kind": "AGENT", "session.id": "s1", "input.value": "second prompt",
                            "output.value": "Turn two done"}, "status": {"code": "ERROR"}},
            {"traceId": t1, "spanId": sid("tool", 1, 0), "parentSpanId": sid("agent", 1), "name": "Skill",
             "kind": "INTERNAL", "scope": scope,
             "attributes": {"openinference.span.kind": "TOOL", "tool.name": "Skill", "session.id": "s1",
                            "input.value": "null", "tool.id": "tu3"}, "status": {"code": "OK"}},
        ])
        self.assertEqual(len({s["spanId"] for s in spans}), 5)
        self.assertEqual((len(t0), len(spans[0]["spanId"])), (32, 16))

    def test_empty_and_malformed_events(self):
        self.assertEqual(drive_c1.events_to_spans([], ["p"], "s"), [])
        junk = [None, 3, "x", [], {"type": "assistant", "message": "not a dict"},
                {"type": "assistant", "message": {"content": "text"}}, {"type": "user", "message": {"content": [1]}}]
        self.assertEqual(drive_c1.events_to_spans(junk, [], "s"), [])

    def test_span_times_from_event_timestamps(self):
        ns = lambda s: drive_c1._unix_nano(s)
        a, b, c = "2026-11-20T06:50:02.268Z", "2026-11-20T06:50:05.000Z", "2026-11-20T06:50:09.500+00:00"
        self.assertEqual(ns(a), 1795157402268000000)   # date -u -d 2026-11-20T06:50:02Z +%s, plus 268 ms
        self.assertEqual((ns(None), ns(3), ns("not a time")), (None, None, None))
        events = [
            {"type": "assistant", "timestamp": a, "message": {"content": [
                {"type": "tool_use", "id": "tu1", "name": "Read", "input": {}},
                {"type": "tool_use", "id": "tu2", "name": "Bash", "input": {}}]}},
            {"type": "user", "timestamp": b, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "tu1", "content": "body"}]}},
            {"type": "assistant", "timestamp": c, "message": {"content": [{"type": "text", "text": "done"}]}},
            {"type": "result", "result": "done"},
        ]
        agent, read, bash = drive_c1.events_to_spans(events, ["p"], "s")
        times = lambda sp: (sp["startTimeUnixNano"], sp["endTimeUnixNano"])
        self.assertEqual(times(agent), (ns(a), ns(c)))
        self.assertEqual(times(read), (ns(a), ns(c)))   # every TOOL span has its turn's times
        self.assertEqual(times(bash), (ns(a), ns(c)))
        self.assertTrue(all(s["startTimeUnixNano"] <= s["endTimeUnixNano"] for s in (agent, read, bash)))
        untimed = drive_c1.events_to_spans(EVENTS, ["first prompt", "second prompt"], "s1")
        self.assertFalse(any("startTimeUnixNano" in s or "endTimeUnixNano" in s for s in untimed))

    def test_turns_past_the_last_prompt_fold_into_the_turn_before(self):
        a, b = "2026-11-20T06:50:02Z", "2026-11-20T06:51:00Z"
        events = [
            {"type": "assistant", "timestamp": a, "message": {"content": [
                {"type": "tool_use", "id": "tu1", "name": "Bash", "input": {"command": "find /"}}]}},
            {"type": "result", "result": "first answer"},
            {"type": "assistant", "timestamp": b, "message": {"content": [
                {"type": "tool_use", "id": "tu2", "name": "Read", "input": {}}]}},
            {"type": "result", "result": "the background task finished"},
        ]
        spans = drive_c1.events_to_spans(events, ["the one prompt"], "s")
        agents = [s for s in spans if s["attributes"]["openinference.span.kind"] == "AGENT"]
        self.assertEqual(len(agents), 1)
        self.assertEqual(agents[0]["attributes"]["input.value"], "the one prompt")
        self.assertEqual(agents[0]["attributes"]["output.value"], "the background task finished")
        self.assertEqual((agents[0]["startTimeUnixNano"], agents[0]["endTimeUnixNano"]),
                         (drive_c1._unix_nano(a), drive_c1._unix_nano(b)))
        self.assertEqual([s["name"] for s in spans[1:]], ["Bash", "Read"])
        self.assertTrue(all(s["parentSpanId"] == agents[0]["spanId"] for s in spans[1:]))
        two = drive_c1.events_to_spans(events, ["p1", "p2"], "s")   # one prompt per turn: no fold
        self.assertEqual(sum(s["attributes"]["openinference.span.kind"] == "AGENT" for s in two), 2)

    def test_unfinished_turn_reads_error(self):
        spans = drive_c1.events_to_spans(EVENTS[:3], [], "s")
        self.assertEqual([s["attributes"]["openinference.span.kind"] for s in spans], ["AGENT", "TOOL", "TOOL"])
        self.assertEqual(spans[0]["status"], {"code": "ERROR"})
        self.assertNotIn("output.value", spans[0]["attributes"])
        self.assertNotIn("input.value", spans[0]["attributes"])


if __name__ == "__main__":
    unittest.main()
