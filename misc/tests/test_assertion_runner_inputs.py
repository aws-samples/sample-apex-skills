#!/usr/bin/env python3
"""Tests for the deterministic assertion runners' exit codes on bad input.

run_knowledge_assertions.py, run_process_assertions.py and
run_artifact_validation.py document exit 2 for invalid inputs. A malformed
or wrong-shaped evals.json, eval_metadata.json or events.jsonl must give 2
and one stderr line (naming the file, except the artifact evals.json line
at :62), not a traceback with exit 1 (the "an
assertion failed" code), and a --workspace outside the skill's workspace
dir must not raise. The controls keep the other exits as they are.

No test calls a model or reaches AWS: each runs a runner's main() on a
fixture tree in a temporary directory.

Run directly with:

    python3 -B misc/tests/test_assertion_runner_inputs.py
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Make misc/evals/scripts importable regardless of CWD.
MISC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(MISC_DIR, "evals", "scripts")
sys.path.insert(0, SCRIPTS_DIR)

import run_artifact_validation  # noqa: E402
import run_knowledge_assertions  # noqa: E402
import run_process_assertions  # noqa: E402
import run_task_evals  # noqa: E402

RUNNERS = {
    "knowledge": (run_knowledge_assertions, "knowledge_assertions",
                  [{"type": "contains", "value": "absent-word"}]),
    "process": (run_process_assertions, "process_assertions",
                [{"type": "tool-called", "tool": "Read"}]),
    "artifact": (run_artifact_validation, "artifact_assertions",
                 {"structural": [{"type": "file-exists", "path": "absent.txt"}]}),
}
GOOD_EVENT = {"type": "assistant", "message": {"content": [{"type": "text", "text": "hello"}]}}
BAD_METADATA = ['{"eval_id": ', "[1]", '{"eval_id": [1]}']
NOT_UTF8 = b'{"type": "assistant", "message": "\xff"}\n'


class _RunnerCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.skill = self.root / "sk"
        self.skill.mkdir()

    def good_evals(self, layer):
        _, key, value = RUNNERS[layer]
        return json.dumps({"evals": [{"id": 1, "prompt": "p", key: value}]})

    def write_evals(self, text):
        (self.skill / "evals.json").write_text(text)

    def write_run(self, metadata_text, event=GOOD_EVENT, base=None):
        run_dir = (base or self.skill / "workspace") / "latest" / "eval-1" / "with_skill" / "run-1"
        (run_dir / "outputs").mkdir(parents=True, exist_ok=True)
        data = event if isinstance(event, bytes) else (json.dumps(event) + "\n").encode()
        (run_dir / "events.jsonl").write_bytes(data)
        (run_dir.parent.parent / "eval_metadata.json").write_text(metadata_text)

    def run_main(self, layer, *extra):
        module = RUNNERS[layer][0]
        err = io.StringIO()
        with mock.patch.object(module, "EVALS_ROOT", self.root), \
                mock.patch.object(run_task_evals, "EVALS_ROOT", self.root), \
                mock.patch.object(sys, "argv", [f"run_{layer}.py", "--skill", "sk", *extra]), \
                contextlib.redirect_stderr(err):
            rc = module.main()
        return rc, err.getvalue().splitlines()

    def assert_invalid(self, layer, filename):
        rc, lines = self.run_main(layer)
        self.assertEqual(rc, 2, lines)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith(f"[{layer}] "), lines)
        self.assertIn(filename, lines[0])

    def assert_each_invalid(self, layer, filename, write, texts):
        for text in texts:
            with self.subTest(text=text):
                write(text)
                self.assert_invalid(layer, filename)

    def write_events(self, event):
        self.write_run(json.dumps({"eval_id": 1}), event=event)


class MalformedInputExitsTwo(_RunnerCase):
    """Must fail on the unfixed runners: each raised, so the process exited 1.

    One subtest differs: `{"evals": [{"id": 1, "knowledge_assertions": 5}]}`
    writes no run dir, so the unfixed runner exits 2 with "no run data found"
    and the subtest fails only on the file name in the line."""

    def test_knowledge_truncated_evals_json(self):
        self.write_evals('{"evals": [')
        self.assert_invalid("knowledge", "evals.json")

    def test_knowledge_truncated_eval_metadata(self):
        self.write_evals(self.good_evals("knowledge"))
        self.assert_each_invalid("knowledge", "eval_metadata.json", self.write_run, BAD_METADATA)

    def test_knowledge_evals_json_is_a_list(self):
        self.assert_each_invalid("knowledge", "evals.json", self.write_evals, [
            "[1, 2]", '{"evals": 5}', '{"evals": [{"id": 1, "knowledge_assertions": 5}]}'])

    def test_knowledge_eval_with_no_id(self):
        self.write_evals(json.dumps({"evals": [{"prompt": "p", "knowledge_assertions": [{"type": "contains", "value": "x"}]}]}))
        self.assert_invalid("knowledge", "evals.json")

    def test_knowledge_events_message_not_an_object(self):
        self.write_evals(self.good_evals("knowledge"))
        self.assert_each_invalid("knowledge", "events.jsonl", self.write_events, [
            {"type": "assistant", "message": "x"}, {"type": "assistant", "message": {"content": None}},
            {"type": "assistant", "message": {"content": 5}}, NOT_UTF8])

    def test_process_truncated_evals_json(self):
        self.write_evals('{"evals": [')
        self.assert_invalid("process", "evals.json")

    def test_process_truncated_eval_metadata(self):
        self.write_evals(self.good_evals("process"))
        self.assert_each_invalid("process", "eval_metadata.json", self.write_run, BAD_METADATA)

    def test_process_evals_json_is_a_list(self):
        self.assert_each_invalid("process", "evals.json", self.write_evals, ["[1, 2]", '{"evals": 5}'])

    def test_process_eval_with_no_id(self):
        self.write_evals(json.dumps({"evals": [{"prompt": "p", "process_assertions": [{"type": "tool-called", "tool": "Read"}]}]}))
        self.assert_invalid("process", "evals.json")

    def test_process_events_message_not_an_object(self):
        self.write_evals(self.good_evals("process"))
        self.assert_each_invalid("process", "events.jsonl", self.write_events, [
            {"type": "assistant", "message": "x"}, {"type": "assistant", "message": {"content": 5}}, NOT_UTF8])

    def test_artifact_truncated_eval_metadata(self):
        self.write_evals(self.good_evals("artifact"))
        self.assert_each_invalid("artifact", "eval_metadata.json", self.write_run, BAD_METADATA)

    def test_artifact_evals_json_is_a_list(self):
        # :62 prints no path, so rc 2 and one line only, as the :61 control below.
        for text in ["[1, 2]", '{"evals": [{"prompt": "p"}]}', '{"evals": 5}']:
            with self.subTest(text=text):
                self.write_evals(text)
                rc, lines = self.run_main("artifact")
                self.assertEqual(rc, 2, lines)
                self.assertEqual(len(lines), 1, lines)


class WorkspaceOutsideSkill(_RunnerCase):
    """Must fail on the unfixed runners: relative_to raised, so the process exited 1."""

    def assert_runs_outside(self, layer):
        self.write_evals(self.good_evals(layer))
        self.write_run(json.dumps({"eval_id": 1}), base=self.root / "elsewhere")
        rc, lines = self.run_main(layer, "--workspace", str(self.root / "elsewhere"))
        self.assertEqual(rc, 1, lines)
        self.assertIn("FAIL", lines[-1])

    def test_knowledge_workspace_outside_skill(self):
        self.assert_runs_outside("knowledge")

    def test_process_workspace_outside_skill(self):
        self.assert_runs_outside("process")


class OtherExitsUnchanged(_RunnerCase):
    """Must pass before and after the fix."""

    def test_missing_evals_json_stays_2(self):
        for layer in RUNNERS:
            with self.subTest(layer=layer):
                rc, lines = self.run_main(layer)
                self.assertEqual(rc, 2, lines)
                self.assertTrue(lines and lines[0].startswith("missing: "), lines)

    def test_no_assertions_stays_0(self):
        self.write_evals(json.dumps({"evals": [{"id": 1, "prompt": "p"}]}))
        for layer in RUNNERS:
            with self.subTest(layer=layer):
                rc, lines = self.run_main(layer)
                self.assertEqual(rc, 0, lines)

    def test_failing_assertion_stays_1(self):
        for layer in RUNNERS:
            with self.subTest(layer=layer):
                self.write_evals(self.good_evals(layer))
                if not (self.skill / "workspace").exists():
                    self.write_run(json.dumps({"eval_id": 1}))
                rc, lines = self.run_main(layer)
                self.assertEqual(rc, 1, lines)
                self.assertIn("FAIL", lines[-1])

    def test_artifact_truncated_evals_json_stays_2(self):
        # Already guarded before this fix (run_artifact_validation.py:61).
        self.write_evals('{"evals": [')
        rc, lines = self.run_main("artifact")
        self.assertEqual(rc, 2, lines)
        self.assertEqual(len(lines), 1, lines)

    def test_unreadable_evals_json_is_not_caught(self):
        # OSError is not a malformed input, so no guard catches it.
        (self.skill / "evals.json").mkdir()
        for layer in RUNNERS:
            with self.subTest(layer=layer):
                with self.assertRaises(OSError):
                    self.run_main(layer)


if __name__ == "__main__":
    unittest.main()
