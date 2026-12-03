"""Offline tests for misc/evals/scripts/check_hygiene.py (issue 399 item 140).

Run from the repo root: python3 -m pytest misc/tests/test_check_hygiene.py
Each test copies the scripts, one passing eval set and its skill into a
temporary tree laid out like the repo, so the real tree is never touched.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SKILL = "update-docs"


class CheckHygienePlaceholders(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        shutil.copytree(REPO / "misc" / "evals" / "scripts", root / "misc" / "evals" / "scripts")
        shutil.copytree(REPO / "misc" / "evals" / SKILL, root / "misc" / "evals" / SKILL)
        shutil.copytree(REPO / "skills" / SKILL, root / "skills" / SKILL)
        self.root = root
        self.evals = root / "misc" / "evals" / SKILL

    def tearDown(self):
        self._tmp.cleanup()

    def run_check(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.root / "misc" / "evals" / "scripts" / "check_hygiene.py"),
             "--skill", SKILL],
            capture_output=True, text=True, timeout=120,
        )

    def edit_json(self, name: str, change) -> None:
        path = self.evals / name
        data = json.loads(path.read_text())
        change(data)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    def assert_fails_on_placeholder(self, name: str) -> None:
        res = self.run_check()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn(f"{name} still has", res.stdout)

    def test_control_copy_passes(self):
        res = self.run_check()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_placeholder_in_triggering_query_fails(self):
        def change(data):
            first = next(e for e in data if e["should_trigger"] is True)
            first["query"] = "<REPLACE: positive prompt that should trigger this skill>"
        self.edit_json("triggering.json", change)
        self.assert_fails_on_placeholder("triggering.json")

    def test_placeholder_in_evals_prompt_fails(self):
        def change(data):
            data["evals"][0]["prompt"] = "<REPLACE: realistic task prompt>"
        self.edit_json("evals.json", change)
        self.assert_fails_on_placeholder("evals.json")

    def test_placeholder_in_evals_expectation_fails(self):
        def change(data):
            data["evals"][0]["expectations"][0] = "<REPLACE: grader-checkable assertion>"
        self.edit_json("evals.json", change)
        self.assert_fails_on_placeholder("evals.json")

    def test_placeholder_in_readme_fails(self):
        readme = self.evals / "README.md"
        readme.write_text(readme.read_text() + "\n<REPLACE: 1-3 sentence scope description>\n")
        self.assert_fails_on_placeholder("README.md")

    def set_expectations(self, value) -> None:
        def change(data):
            data["evals"][0]["expectations"] = value
        self.edit_json("evals.json", change)

    def write_raw(self, name: str, value) -> None:
        (self.evals / name).write_text(json.dumps(value) + "\n")

    def assert_shape_fails(self, text: str) -> None:
        res = self.run_check()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn(text, res.stdout)

    def test_expectations_not_a_list_fails(self):
        """A number stopped hygiene on a traceback, and a string or an object was
        counted by its letters or keys. Each now fails, naming the case."""
        for value in (5, "abc", {"a": 1, "b": 2, "c": 3}):
            with self.subTest(value=value):
                self.set_expectations(value)
                self.assert_shape_fails("evals.json prompt id=1: expectations must be a list of strings")

    def test_expectations_entry_not_a_string_fails(self):
        self.set_expectations(["a", "b", 3])
        self.assert_shape_fails("evals.json prompt id=1: expectations must be a list of strings")

    def test_falsy_expectations_fail_the_minimum(self):
        for value in (None, 0, False, "", {}):
            with self.subTest(value=value):
                self.set_expectations(value)
                self.assert_shape_fails("evals.json prompt id=1 has 0 expectations (<3)")

    def test_triggering_not_a_list_of_objects_fails(self):
        entries = json.loads((self.evals / "triggering.json").read_text())
        for value in (5, None, "abc", {"query": "q", "should_trigger": True}):
            with self.subTest(value=value):
                self.write_raw("triggering.json", value)
                self.assert_shape_fails("triggering.json must be a list")
        self.write_raw("triggering.json", entries + ["x"])
        self.assert_shape_fails(f"triggering.json[{len(entries)}] must be an object")

    def test_evals_json_shape_fails(self):
        data = json.loads((self.evals / "evals.json").read_text())
        for value in ([data], 5):
            with self.subTest(top=type(value).__name__):
                self.write_raw("evals.json", value)
                self.assert_shape_fails("evals.json must be an object")
        for value in (5, "abc", {"a": 1}):
            with self.subTest(evals=value):
                self.write_raw("evals.json", dict(data, evals=value))
                self.assert_shape_fails("evals.json evals must be a list")
        self.write_raw("evals.json", dict(data, evals=data["evals"] + ["x"]))
        self.assert_shape_fails(f"evals.json evals[{len(data['evals'])}] must be an object")

    def test_run_all_evals_stops_on_a_bad_triggering_json(self):
        self.write_raw("triggering.json", 5)
        code = (
            "import run_all_evals as r; "
            f"print(r.process_skill({SKILL!r}, model_flag=None, runs_flag=None, "
            "workers_flag=None, skip_triggering=True, resolved_model='', "
            "resolved_provider='', resolved_runs=1)['error'])"
        )
        res = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
            cwd=self.root / "misc" / "evals" / "scripts",
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("triggering.json must be a list of objects", res.stdout)

    def set_knowledge(self, assertions: list) -> None:
        def change(data):
            data["evals"][0]["knowledge_assertions"] = assertions
        self.edit_json("evals.json", change)

    def assert_knowledge_fails(self, text: str) -> None:
        res = self.run_check()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("knowledge_assertions[1]", res.stdout)
        self.assertIn(text, res.stdout)

    FLAT = {"type": "must-contain", "pattern": "docs", "source": "README.md"}

    def group(self, **over) -> dict:
        g = {
            "group": "depth",
            "weight": 0.5,
            "assertions": [
                {"type": "must-contain", "pattern": "mkdocs", "source": "README.md"},
                {"type": "must-contain", "pattern": "nav", "source": "README.md",
                 "when_parent_matches": "mkdocs", "weight": 2},
            ],
        }
        g.update(over)
        return g

    def test_valid_group_passes(self):
        self.set_knowledge([self.FLAT, self.group()])
        res = self.run_check()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_group_with_unknown_nested_type_fails(self):
        g = self.group()
        g["assertions"][1]["type"] = "must-match"
        self.set_knowledge([self.FLAT, g])
        self.assert_knowledge_fails("child[1]: unknown assertion type 'must-match'")

    def test_group_with_empty_assertions_fails(self):
        self.set_knowledge([self.FLAT, self.group(assertions=[])])
        self.assert_knowledge_fails("must have a non-empty 'assertions' list")

    def test_group_weight_above_one_fails(self):
        self.set_knowledge([self.FLAT, self.group(weight=2)])
        self.assert_knowledge_fails("Group 'weight' must be a float between 0 and 1")

    def test_group_with_bad_when_parent_matches_fails(self):
        g = self.group()
        g["assertions"][1]["when_parent_matches"] = "("
        self.set_knowledge([self.FLAT, g])
        self.assert_knowledge_fails("invalid 'when_parent_matches' regex")

    def test_group_with_non_object_child_fails(self):
        self.set_knowledge([self.FLAT, self.group(assertions=["mkdocs"])])
        self.assert_knowledge_fails("every group 'assertions' entry must be an object")

    def test_non_object_entry_fails(self):
        self.set_knowledge([self.FLAT, "mkdocs"])
        self.assert_knowledge_fails("must be an object")

    def test_flat_entry_unknown_type_still_fails(self):
        self.set_knowledge([self.FLAT, dict(self.FLAT, type="must-match")])
        self.assert_knowledge_fails("Unknown assertion type: 'must-match'")

    OK_STRUCTURAL = {"type": "file-exists", "path": "README.md"}
    OK_PROCESS = {"type": "tool-called", "tool": "Bash"}
    NOT_LISTS = (5, 1.5, True, "abc", {"type": "file-exists"})
    FALSY_NOT_LISTS = (None, 0, False, "", {})

    def set_case(self, **fields) -> None:
        def change(data):
            data["evals"][0].update(fields)
        self.edit_json("evals.json", change)

    def assert_warns(self, *texts: str) -> str:
        res = self.run_check()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        for text in texts:
            self.assertIn(f"evals.json prompt id=1: {text}", res.stdout)
        return res.stdout

    def test_artifact_non_object_entries_warn_and_go_on(self):
        self.set_case(artifact_assertions={
            "structural": [self.OK_STRUCTURAL, "x", 5, None],
            "validators": [["script"], {"type": "shellcheck"}]})
        out = self.assert_warns("structural[1] must be an object", "structural[2] must be an object",
                                "structural[3] must be an object", "validators[0] must be an object")
        self.assertNotIn("structural[0]", out)
        self.assertNotIn("validators[1]", out)

    def test_artifact_value_not_a_list_warns(self):
        for key in ("structural", "validators"):
            for value in self.NOT_LISTS:
                with self.subTest(key=key, value=value):
                    self.set_case(artifact_assertions={key: value})
                    self.assert_warns(f"{key} must be a list")

    def test_artifact_falsy_value_is_empty(self):
        self.set_case(artifact_assertions={"structural": None, "validators": 0})
        res = self.run_check()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_artifact_unhashable_type_warns(self):
        self.set_case(artifact_assertions={"structural": [{"type": ["x"]}],
                                           "validators": [{"type": {"a": 1}}]})
        self.assert_warns("structural[0] has unknown type", "validators[0] has unknown type")

    def test_structural_type_list_matches_the_runner(self):
        self.set_case(artifact_assertions={
            "structural": [{"type": "hcl-attribute-check"}, {"type": "json-schema"}]})
        out = self.assert_warns("structural[1] has unknown type 'json-schema'")
        self.assertNotIn("structural[0]", out)

    def test_process_assertions_not_a_list_warns(self):
        for value in self.NOT_LISTS + self.FALSY_NOT_LISTS:
            with self.subTest(value=value):
                self.set_case(process_assertions=value)
                self.assert_warns("process_assertions must be a list")

    def test_process_assertions_non_object_entry_warns(self):
        self.set_case(process_assertions=[self.OK_PROCESS, "x", 5, None])
        out = self.assert_warns("process_assertions[1] must be an object",
                                "process_assertions[2] must be an object",
                                "process_assertions[3] must be an object")
        self.assertNotIn("process_assertions[0]", out)

    def test_process_assertions_list_passes(self):
        self.set_case(process_assertions=[])
        res = self.run_check()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_unattributed_negative_is_reported_one_indexed(self):
        """The sibling map numbers negatives 1-indexed; the warning must too."""
        readme = self.evals / "README.md"
        text = readme.read_text()
        old = "negatives 9, 21 ("
        self.assertEqual(text.count(old), 1)
        readme.write_text(text.replace(old, "negative 9 ("))
        res = self.run_check()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("negative indices (1-indexed): [21]", res.stdout)

    def test_run_all_evals_reports_unattributed_negative_one_indexed(self):
        """run_all_evals prints the same warning as hygiene, with the same number."""
        readme = self.evals / "README.md"
        readme.write_text(readme.read_text().replace("negatives 9, 21 (", "negative 9 ("))
        code = (
            "import run_all_evals as r; "
            f"print(r.process_skill({SKILL!r}, model_flag=None, runs_flag=None, "
            "workers_flag=None, skip_triggering=True, resolved_model='', "
            "resolved_provider='', resolved_runs=1)['hygiene'].warnings)"
        )
        res = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
            cwd=self.root / "misc" / "evals" / "scripts",
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("negative indices (1-indexed): [21]", res.stdout)

    def edit_case(self, index: int, **fields) -> None:
        def change(data):
            data["evals"][index].update(fields)
        self.edit_json("evals.json", change)

    def assert_case_warns(self, *texts: str) -> None:
        res = self.run_check()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        for text in texts:
            self.assertIn(text, res.stdout)

    def test_list_or_object_id_warns_and_goes_on(self):
        for value in (["a"], {"a": 1}):
            with self.subTest(value=value):
                self.edit_case(0, id=value)
                self.edit_case(1, files=5)
                self.assert_case_warns(
                    "evals.json prompt index 0: id must not be a list or an object",
                    "evals.json prompt id=2: files must be a list")

    def test_files_not_a_list_warns(self):
        for value in (5, 1.5, True, "ab", {"a": 1}):
            with self.subTest(value=value):
                self.edit_case(0, files=value)
                self.assert_case_warns("evals.json prompt id=1: files must be a list")

    def test_files_falsy_value_is_empty(self):
        for value in (None, 0, False, "", {}, []):
            with self.subTest(value=value):
                self.edit_case(0, files=value)
                res = self.run_check()
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_files_non_string_entry_warns(self):
        self.edit_case(0, files=["eval-1/README.md", 5, ["a"], {"a": 1}, True])
        self.assert_case_warns(*(f"evals.json prompt id=1: files[{i}] must be a string"
                                 for i in (1, 2, 3, 4)))


if __name__ == "__main__":
    unittest.main()
