#!/usr/bin/env python3
"""Malformed process and artifact assertion entries: evaluate(),
run_structural_assertions(), run_validators() and validate_run() score them
as failed entries instead of stopping the run, and the regression report
and the artifact CLI list a failed entry of any shape."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Make misc/evals/scripts importable regardless of CWD.
MISC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = Path(MISC_DIR).parent
sys.path.insert(0, os.path.join(MISC_DIR, "evals", "scripts"))

import artifact_validation as av  # noqa: E402
import process_assertions as pa  # noqa: E402
import regression  # noqa: E402
import run_artifact_validation as rav  # noqa: E402
from parse_trajectory import parse_events  # noqa: E402

TRAJ = parse_events([])
OK_PROCESS = {"type": "step-count", "max": 99}
OK_ARTIFACT = {"type": "file-count", "glob": "*.tf", "max": 99}
NON_OBJECTS = ("a string", 5, None, [OK_PROCESS], True)


def _tmpdir(test: unittest.TestCase) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="evals-pa-"))
    test.addCleanup(shutil.rmtree, tmp, True)
    return tmp


class ProcessEntries(unittest.TestCase):
    """A malformed process assertion entry is one failed entry."""

    def test_non_object_entry_is_one_failed_entry(self):
        for bad in NON_OBJECTS:
            with self.subTest(bad=bad):
                res = pa.evaluate(TRAJ, [OK_PROCESS, bad])
                self.assertEqual((res.passed, res.failed, res.total), (1, 1, 2))
                self.assertEqual(res.results[-1].evidence,
                                 f"Assertion must be an object, got {type(bad).__name__}")
                self.assertIsNone(res.results[-1].failure_class)
                json.dumps(res.to_dict())

    def test_assertions_not_a_list_is_one_failed_entry(self):
        for bad in (5, "abc", OK_PROCESS):
            with self.subTest(bad=bad):
                res = pa.evaluate(TRAJ, bad)
                self.assertEqual((res.passed, res.failed, res.total), (0, 1, 1))
                self.assertEqual(res.results[0].evidence,
                                 f"process_assertions must be a list, got {type(bad).__name__}")

    def test_entry_its_check_cannot_read_is_one_failed_entry(self):
        for bad, error in (({"type": "tool-called"}, "KeyError"),
                           ({"type": "tool-sequence", "sequence": 5}, "TypeError"),
                           ({"type": "step-count", "max": "x"}, "TypeError")):
            with self.subTest(bad=bad):
                res = pa.evaluate(TRAJ, [OK_PROCESS, bad])
                self.assertEqual((res.passed, res.total), (1, 2))
                self.assertTrue(res.results[-1].evidence.startswith(f"assertion raised {error}: "))
                self.assertEqual(res.failure_classes, {"error": 1})

    def test_type_that_is_not_a_string_is_unknown(self):
        res = pa.evaluate(TRAJ, [{"type": ["x"]}])
        self.assertEqual(res.results[0].evidence, "Unknown assertion type: '['x']'")


class ArtifactEntries(unittest.TestCase):
    """A malformed structural or validator entry is one failed result."""

    def test_non_object_structural_entry_is_one_failed_entry(self):
        root = _tmpdir(self)
        for bad in NON_OBJECTS:
            with self.subTest(bad=bad):
                res = av.run_structural_assertions(root, [OK_ARTIFACT, bad])
                self.assertEqual([r.status for r in res], ["passed", "failed"])
                self.assertEqual(res[-1].evidence,
                                 f"Assertion must be an object, got {type(bad).__name__}")

    def test_structural_not_a_list_is_one_failed_entry(self):
        root = _tmpdir(self)
        for bad in (5, "abc", OK_ARTIFACT):
            with self.subTest(bad=bad):
                res = av.run_structural_assertions(root, bad)
                self.assertEqual([(r.status, r.evidence) for r in res],
                                 [("failed", f"structural must be a list, got {type(bad).__name__}")])

    def test_structural_entry_its_check_cannot_read_is_one_failed_entry(self):
        root = _tmpdir(self)
        for bad, error in (({"type": "file-exists"}, "KeyError"),
                           ({"type": "file-count", "glob": "*", "min": "x"}, "TypeError"),
                           ({"type": ["x"]}, None)):
            with self.subTest(bad=bad):
                res = av.run_structural_assertions(root, [bad])[0]
                self.assertEqual(res.status, "failed")
                if error:
                    self.assertTrue(res.evidence.startswith(f"assertion raised {error}: "))
                    self.assertEqual(res.failure_class, "error")
                else:
                    self.assertEqual(res.evidence, "Unknown structural assertion type: '['x']'")

    def test_malformed_validator_entry_is_one_failed_result(self):
        root = _tmpdir(self)
        for bad, detail in ((5, "Validator must be an object, got int"),
                            ("terraform-fmt", "Validator must be an object, got str"),
                            (None, "Validator must be an object, got NoneType"),
                            ({"type": ["x"]}, "Unknown validator type: '['x']'"),
                            ({"type": "script"}, "validator raised KeyError: 'path'")):
            with self.subTest(bad=bad):
                res = av.run_validators(root, [bad], REPO_ROOT)
                self.assertEqual([(r.status, r.detail) for r in res], [("failed", detail)])
        self.assertEqual([(r.status, r.detail) for r in av.run_validators(root, 5, REPO_ROOT)],
                         [("failed", "validators must be a list, got int")])

    def test_unreadable_config_is_one_failed_result(self):
        root = _tmpdir(self)
        for config, evidence in ((5, "artifact_assertions must be an object, got int"),
                                 ([OK_ARTIFACT], "artifact_assertions must be an object, got list"),
                                 ({"root_glob": 5}, "root_glob 5 cannot be read: "),
                                 ({"root_glob": "/abs/*"}, "root_glob '/abs/*' cannot be read: ")):
            with self.subTest(config=config):
                res = av.validate_run(root, config, REPO_ROOT)
                self.assertEqual([r.status for r in res.structural_results], ["failed"])
                self.assertTrue(res.structural_results[0].evidence.startswith(evidence))
                self.assertEqual(res.artifact_root, ".")
                json.dumps(res.to_dict())

    def test_null_structural_or_validators_is_empty(self):
        res = av.validate_run(_tmpdir(self), {"structural": None, "validators": None}, REPO_ROOT)
        self.assertEqual((res.structural_results, res.validator_results), ([], []))

    def test_hcl_resource_exists_reads_a_resource_block(self):
        root = _tmpdir(self)
        (root / "main.tf").write_text('data "aws_iam_role" "main" {\n}\n'
                                      '# resource "aws_s3_bucket" "logs" {\n'
                                      'my_resource "aws_s3_bucket" "mine" {\n}\n'
                                      '/*\nresource "aws_s3_bucket" "old" {\n}\n*/\n'
                                      'locals {\n  doc = <<EOT\nresource "aws_iam_role" "doc" {\n}\nEOT\n'
                                      '  tab = <<-EOT\n    resource "aws_iam_role" "tab" {\n    }\n    EOT\n}\n'
                                      'resource "aws_eks_cluster" "main" {\n  name = "demo"\n}\n')
        for rtype, rname, status in (("aws_eks_cluster", "main", "passed"),
                                     ("eks_cluster", "main", "failed"),
                                     ("aws_iam_role", "main", "failed"),
                                     ("aws_s3_bucket", "logs", "failed"),
                                     ("", "main", "failed"),
                                     ("aws_s3_bucket", "mine", "failed"),
                                     ("aws_s3_bucket", "old", "failed"),
                                     ("aws_iam_role", "doc", "failed"),
                                     ("aws_iam_role", "tab", "failed")):
            with self.subTest(rtype=rtype, rname=rname):
                res = av.run_structural_assertions(
                    root, [{"type": "hcl-resource-exists", "resource_type": rtype, "resource_name": rname}])
                self.assertEqual(res[0].status, status, res[0].evidence)

    def test_artifact_cli_prints_failed_entry_of_any_shape(self):
        tmp = _tmpdir(self)
        (tmp / "eval-1" / "with_skill" / "run-1" / "outputs").mkdir(parents=True)
        (tmp / "eval-1" / "eval_metadata.json").write_text(json.dumps({"eval_id": 1}))
        target = {"own_eval_dir": tmp, "classes": [], "workspace": tmp}
        cases = [{"id": 1, "artifact_assertions": {"structural": ["a string"], "validators": [5]}}]
        argv = ["run_artifact_validation.py", "--skill", "x", "--workspace", str(tmp)]
        err = io.StringIO()
        with mock.patch.object(rav, "resolve_target", return_value=target), \
                mock.patch.object(rav, "target_cases", return_value=cases), \
                mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(err):
            rc = rav.main()
        self.assertEqual(rc, 1)
        for line in ("FAIL: str: Assertion must be an object, got str",
                     "FAIL: int: Validator must be an object, got int", "TOTAL: 0/2"):
            self.assertIn(line, err.getvalue())


class ArtifactPathsStayInside(unittest.TestCase):
    """A path, glob, root_glob or script path that leaves its root is one failed entry."""

    def setUp(self):
        self.tmp = _tmpdir(self)
        self.out = self.tmp / "run" / "outputs"
        self.out.mkdir(parents=True)
        (self.tmp / "secret.txt").write_text("TOKEN")
        self.script = self.tmp / "x.sh"
        self.script.write_text("#!/bin/sh\nexit 0\n")
        self.script.chmod(0o755)

    def test_structural_path_outside_the_root_is_one_failed_entry(self):
        for bad, pattern in (({"type": "file-exists", "path": "../../secret.txt"}, "../../secret.txt"),
                             ({"type": "contains", "file": "../../secret.txt", "pattern": "TOKEN"},
                              "../../secret.txt"),
                             ({"type": "file-count", "glob": "../../*.txt", "min": 1}, "../../*.txt")):
            with self.subTest(bad=bad):
                res = av.run_structural_assertions(self.out, [bad])[0]
                self.assertEqual((res.status, res.evidence),
                                 ("failed", f"assertion raised ValueError: {pattern!r} leaves its root"))

    def test_root_glob_outside_outputs_is_one_failed_entry(self):
        res = av.validate_run(self.out, {"root_glob": "..", "structural": [OK_ARTIFACT]}, REPO_ROOT)
        self.assertEqual([(r.status, r.evidence) for r in res.structural_results],
                         [("failed", "root_glob '..' cannot be read: ValueError: '..' leaves its root")])

    def test_script_path_outside_the_repo_is_one_failed_result(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        for path in (str(self.script), "../x.sh"):
            with self.subTest(path=path):
                res = av.run_validators(self.out, [{"type": "script", "path": path}], repo)
                self.assertEqual([(r.status, r.detail) for r in res],
                                 [("failed", f"validator raised ValueError: {path!r} leaves its root")])

    def test_inside_paths_still_pass(self):
        (self.out / "a..b.txt").write_text("TOKEN")
        res = av.run_structural_assertions(self.out, [
            {"type": "file-exists", "path": "a..b.txt"},
            {"type": "contains", "file": "./a..b.txt", "pattern": "TOKEN"}])
        self.assertEqual([r.status for r in res], ["passed", "passed"])


class RegressionListsMalformedEntries(unittest.TestCase):
    """The regression report's failed-assertion lists read an entry of any shape."""

    def test_failed_entry_of_any_shape_is_listed(self):
        tmp = _tmpdir(self)
        run = tmp / "eval-1" / "with_skill" / "run-1"
        run.mkdir(parents=True)
        process = pa.evaluate(TRAJ, ["a string", 5])
        (run / "process-assertions.json").write_text(json.dumps(process.to_dict()))
        artifact = av.validate_run(run, {"structural": ["a string", 5], "validators": [5]}, REPO_ROOT)
        (run / "artifact-validation.json").write_text(json.dumps(artifact.to_dict()))
        failed = regression.gather_failed_assertions(tmp, "process_assertions", "eval-1")
        self.assertEqual([(f["type"], f["description"]) for f in failed],
                         [("unknown", "?"), ("unknown", "?")])
        failed = regression.gather_failed_assertions(tmp, "artifact_validation", "eval-1")
        self.assertEqual([(f["type"], f["detail"]) for f in failed],
                         [("unknown", "?"), ("unknown", "?"),
                          ("5", "Validator must be an object, got int")])

    def test_value_that_is_one_object_is_listed_as_unknown(self):
        tmp = _tmpdir(self)
        run = tmp / "eval-1" / "with_skill" / "run-1"
        run.mkdir(parents=True)
        process = pa.evaluate(TRAJ, {"type": "tool-called", "tool": "Bash", "description": "calls bash"})
        (run / "process-assertions.json").write_text(json.dumps(process.to_dict()))
        artifact = av.validate_run(run, {"structural": {"type": "file-exists", "path": "main.tf"}}, REPO_ROOT)
        (run / "artifact-validation.json").write_text(json.dumps(artifact.to_dict()))
        failed = regression.gather_failed_assertions(tmp, "process_assertions", "eval-1")
        self.assertEqual([(f["type"], f["description"]) for f in failed], [("unknown", "?")])
        failed = regression.gather_failed_assertions(tmp, "artifact_validation", "eval-1")
        self.assertEqual([(f["type"], f["detail"]) for f in failed], [("unknown", "?")])


NAN = float("nan")
BASH = parse_events([{"type": "assistant", "message": {"content": [
    {"type": "tool_use", "name": "Bash", "input": {}}]}}])


class MalformedEntriesFail(unittest.TestCase):
    """A malformed entry of each form below is one failed entry naming the problem."""

    def assert_process_fails(self, traj, entry, evidence):
        res = pa.evaluate(traj, [entry])
        self.assertEqual((res.passed, res.failed), (0, 1))
        self.assertIn(evidence, res.results[0].evidence)

    def assert_structural_fails(self, root, entry, evidence):
        res = av.run_structural_assertions(root, [entry])
        self.assertEqual([r.status for r in res], ["failed"])
        self.assertIn(evidence, res[0].evidence)

    def test_misspelled_bound_key(self):
        for entry in ({"type": "step-count", "mni": 2},
                      {"type": "tool-call-count", "tool": "Bash", "mni": 1}):
            with self.subTest(entry=entry):
                self.assert_process_fails(TRAJ, entry, "unknown key(s) ['mni']")
        root = _tmpdir(self)
        (root / "main.tf").write_text("")
        self.assert_structural_fails(root, {"type": "file-count", "glob": "*.tf", "mn": 5},
                                     "unknown key(s) ['mn']")

    def test_count_with_no_bound(self):
        self.assert_process_fails(TRAJ, {"type": "tool-call-count", "tool": "Bash"},
                                  "needs 'min' or 'max'")
        self.assert_structural_fails(_tmpdir(self), {"type": "file-count", "glob": "*.md"},
                                     "needs 'min' or 'max'")

    def test_no_tool_called_tool_not_a_string(self):
        self.assert_process_fails(BASH, {"type": "no-tool-called", "tool": ["Bash"]},
                                  "'tool' must be a string, got list")

    def test_nan_bound(self):
        for traj, entry, key in (
                (BASH, {"type": "step-count", "max": NAN}, "max"),
                (TRAJ, {"type": "tool-call-count", "tool": "Bash", "min": NAN}, "min"),
                (BASH, {"type": "tool-called", "tool": "Bash", "max": NAN}, "max"),
                (TRAJ, {"type": "tool-effectiveness", "max_consecutive_no_progress": NAN},
                 "max_consecutive_no_progress")):
            with self.subTest(entry=entry):
                self.assert_process_fails(traj, entry, f"assertion raised ValueError: '{key}' is NaN")
        self.assert_structural_fails(_tmpdir(self), {"type": "file-count", "glob": "*.md", "min": NAN},
                                     "assertion raised ValueError: 'min' is NaN")

    def test_step_count_max_null(self):
        self.assert_process_fails(BASH, {"type": "step-count", "max": None},
                                  "'max' must be a number, got NoneType")
        self.assert_process_fails(BASH, {"type": "step-count", "max": True},
                                  "'max' must be a number, got bool")

    def test_contains_flags_other_than_i(self):
        root = _tmpdir(self)
        (root / "main.tf").write_text("Secret: abc\n")
        for atype in ("contains", "not-contains"):
            with self.subTest(atype=atype):
                self.assert_structural_fails(
                    root, {"type": atype, "file": "main.tf", "pattern": "secret", "flags": "I"},
                    "'flags' must be \"i\", got 'I'")

    def test_hcl_resource_type_is_literal(self):
        root = _tmpdir(self)
        (root / "main.tf").write_text('resource "aws_s3_bucket" "logs" {\n}\n')
        self.assert_structural_fails(
            root, {"type": "hcl-resource-exists", "resource_type": ".*", "resource_name": "logs"},
            "HCL block '.* \"logs\"' not found")

    def test_script_args_a_string(self):
        root = _tmpdir(self)
        script = root / "argv.sh"
        script.write_text('#!/bin/sh\necho "argc=$#"\n')
        script.chmod(0o755)
        res = av.run_validators(root, [{"type": "script", "path": "argv.sh", "args": "{root}"}], root)
        self.assertEqual([(r.status, r.detail) for r in res],
                         [("failed", "validator raised TypeError: 'args' must be a list, got str")])

    def test_empty_tool_sequence(self):
        self.assert_process_fails(TRAJ, {"type": "tool-sequence", "sequence": []},
                                  "'sequence' is empty: []")


if __name__ == "__main__":
    unittest.main()
