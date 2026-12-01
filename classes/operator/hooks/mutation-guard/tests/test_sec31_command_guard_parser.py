"""Regression tests for static shell forms that previously bypassed both guards."""

import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[5]
COPIES = {
    "secret_deny/class": "classes/apex-base/hooks/secret-deny/secret_deny.py",
    "secret_deny/plugin": "plugins/apex/hooks/apex-base/secret-deny/secret_deny.py",
    "mutation_guard/class": "classes/operator/hooks/mutation-guard/mutation_guard.py",
    "mutation_guard/plugin": "plugins/apex/hooks/operator/mutation-guard/mutation_guard.py",
}

BYPASSES = {
    "comment_quotes": "echo hi # don't\nkubectl get secrets -o yaml\nkubectl delete pod x # won't",
    "heredoc_body_quotes": (
        "cat <<EOF\n'\nEOF\nkubectl get secrets -o yaml\nkubectl delete pod x\n"
        "cat <<EOF\n'\nEOF"
    ),
    "brace_built_words": "{kubectl,get} secrets -o yaml; {kubectl,delete} pod x",
}

NEAR_FORMS = {
    "comment_quotes": "printf ok # a real comment with ' and \" quotes",
    "heredoc_body_quotes": "cat <<EOF\na real body with ' and \" quotes\nEOF",
    "brace_built_words": "printf '%s\\n' file{1,2}",
}


def load(copy):
    path = ROOT / COPIES[copy]
    spec = importlib.util.spec_from_file_location("sec31_" + copy.replace("/", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("copy", COPIES)
@pytest.mark.parametrize("source,command", BYPASSES.items())
def test_bypass_is_denied(copy, source, command):
    assert load(copy).shell_reason(command), f"{copy} allowed {source}"


@pytest.mark.parametrize("copy", COPIES)
@pytest.mark.parametrize("source,command", NEAR_FORMS.items())
def test_near_form_is_allowed(copy, source, command):
    assert load(copy).shell_reason(command) is None, f"{copy} denied {source}"


@pytest.mark.parametrize("copy", COPIES)
def test_env_split_string_stays_blocked(copy):
    assert load(copy).shell_reason("env -S 'printf ok'")
