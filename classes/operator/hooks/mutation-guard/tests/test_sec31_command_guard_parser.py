"""Regression tests for static shell forms that previously bypassed both guards."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest


ROOT = Path(__file__).resolve().parents[5]
COPIES = {
    "secret_deny/class": "classes/apex-base/hooks/secret-deny/secret_deny.py",
    "secret_deny/plugin": "plugins/apex/hooks/apex-base/secret-deny/secret_deny.py",
    "mutation_guard/class": "classes/operator/hooks/mutation-guard/mutation_guard.py",
    "mutation_guard/plugin": "plugins/apex/hooks/operator/mutation-guard/mutation_guard.py",
}

ALL_GUARD_BYPASSES = {
    "comment_quotes": "echo hi # don't\nkubectl get secrets -o yaml\nkubectl delete pod x # won't",
    "heredoc_body_quotes": (
        "cat <<EOF\n'\nEOF\nkubectl get secrets -o yaml\nkubectl delete pod x\n"
        "cat <<EOF\n'\nEOF"
    ),
    "brace_built_words": "{kubectl,get} secrets -o yaml; {kubectl,delete} pod x",
}

UNREADABLE_BYPASSES = {
    "ansi_c_decode_error_mutation": "echo $'\\cß'; kubectl delete pod x",
    "ansi_c_decode_error_secret": "echo $'\\cß'; kubectl get secrets -o yaml",
    "brace_sequence_command_secret": "kube{c..c}tl get secrets -o yaml",
    "brace_sequence_command_mutation": "kube{c..c}tl delete pod x",
    "brace_sequence_helm_command": "he{l..l}m install release chart",
    "brace_sequence_nested_shell": "bash -c 'kube{c..c}tl delete pod x'",
    "brace_sequence_plus_verb": "kubectl de{l..l..+1}ete pod x",
    "brace_sequence_plus_command": "kube{c..c..+1}tl delete pod x",
    "brace_sequence_plus_number": "ec{+2..2}",
    "heredoc_operators_65": "echo " + "<<a " * 65,
    "heredoc_operators_split_80": "bash -c '" + "<<a " * 40 + "'; bash -c '" + "<<a " * 40 + "'",
}

GUARD_BYPASSES = {
    "secret_deny": {
        "locale_translatable_quote": "$\"kubectl\" get secrets -o yaml",
        "env_alt_path": "env -P /tmp kubectl get secret x -o yaml",
        "nested_comma_brace": "{{kubectl,get},secrets} -o yaml",
        "env_bundled_unset": "env -iu HOME kubectl get secrets -o yaml",
        "env_bundled_chdir": "env -iC /tmp kubectl get secrets -o yaml",
        "env_bundled_alt_path": "env -iP /tmp kubectl get secrets -o yaml",
        "env_bundled_login_class": "env -iL 0 kubectl get secrets -o yaml",
        "env_bundled_user": "env -iU nobody kubectl get secrets -o yaml",
        "env_abbreviated_unset": "env --uns HOME kubectl get secrets -o yaml",
        "env_abbreviated_chdir": "env --chd /tmp kubectl get secrets -o yaml",
        "env_argv0_short": "env -a foo kubectl get secrets -o yaml",
        "env_argv0_long": "env --argv0 foo kubectl get secrets -o yaml",
        "env_argv0_equals": "env --argv0=foo kubectl get secrets -o yaml",
        "line_continuation_command": "kube\\\nctl get secrets -o yaml",
        "line_continuation_verb": "kubectl ge\\\nt secrets -o yaml",
        "malformed_brace_close": "kubectl get {--cache-dir=/tmp/c},secrets} -o yaml",
        "brace_sequence_resource": "kubectl get {s..s}ecrets -o yaml",
        "nested_brace_sequence_resource": "kubectl get {x,{s..s}ecrets} -o yaml",
        "joined_comment_marker": "printf '%s' X\\\n# ; kubectl get secrets -o yaml",
        "joined_quoted_heredoc_delimiter": (
            "cat <<\"EO\\\nF\"\nbody\nEOF\nkubectl get secrets -o yaml"
        ),
        "env_bare_dash": "env - kubectl get secrets -o yaml",
    },
    "mutation_guard": {
        "locale_translatable_quote": "kubectl $\"delete\" pod x",
        "env_alt_path": "env -P /tmp kubectl delete pod x",
        "env_login_class": "env -L 0 kubectl delete pod x",
        "brace_sequence_verb": "kubectl de{l..l}ete pod x",
        "nested_comma_brace": "{{kubectl,delete},pod} x",
        "env_bundled_unset": "env -iu HOME kubectl delete pod x",
        "env_bundled_chdir": "env -iC /tmp kubectl delete pod x",
        "env_bundled_alt_path": "env -iP /tmp kubectl delete pod x",
        "env_bundled_login_class": "env -iL 0 kubectl delete pod x",
        "env_bundled_user": "env -iU nobody kubectl delete pod x",
        "env_abbreviated_unset": "env --uns HOME kubectl delete pod x",
        "env_abbreviated_chdir": "env --chd /tmp kubectl delete pod x",
        "quoted_control_argument": "kubectl --context ';' delete pod x",
        "compound_command": "if kubectl delete pod x; then :; fi",
        "ansi_c_guarded_verb": "kubectl $'\\x64elete' pod x",
        "env_argv0_short": "env -a foo kubectl delete pod x",
        "env_argv0_long": "env --argv0 foo kubectl delete pod x",
        "env_argv0_equals": "env --argv0=foo kubectl delete pod x",
        "brace_sequence_terraform_apply": "terraform ap{p..p}ly",
        "brace_sequence_terraform_destroy": "terraform de{s..s}troy",
        "brace_sequence_kubectl_subverb": "kubectl rollout re{s..s}tart deploy x",
        "brace_sequence_eksctl": "eksctl de{l..l}ete cluster x",
        "brace_sequence_aws": "aws eks de{l..l}ete-cluster --name x",
        "line_continuation_command": "kube\\\nctl delete pod x",
        "line_continuation_verb": "kubectl del\\\nete pod x",
        "malformed_brace_close": "kubectl {--cache-dir=/tmp/c},delete} pod x",
        "joined_comment_marker": "printf '%s' X\\\n# ; kubectl delete pod x",
        "joined_quoted_heredoc_delimiter": (
            "cat <<\"EO\\\nF\"\nbody\nEOF\nkubectl delete pod x"
        ),
        "env_bare_dash": "env - kubectl delete pod x",
    },
}

NEAR_FORMS = {
    "comment_quotes": "printf ok # a real comment with ' and \" quotes",
    "heredoc_body_quotes": "cat <<EOF\na real body with ' and \" quotes\nEOF",
    "heredoc_operators_64": "echo " + "<<a " * 64,
    "several_here_documents": "cat <<EOF > a.txt\nhello\nEOF\ncat <<'EOT' > b.txt\nthere\nEOT\ncat <<-END\n\tindented\n\tEND",
    "brace_expansion_argument": "printf '%s\\n' file{1,2}",
    "brace_product_paths": "mkdir -p {dev,stage,prod}/{app,infra}/{tf,helm}",
    "brace_product_word": "echo {a,b}{c,d}{e,f}{g,h}",
    "parameter_default_commas": "\n".join(["v=${V:-a,b}"] * 8),
    "separate_brace_words": " ".join(f"x{k}{{a,b}}" for k in range(8)),
    "parameter_case_operator": "\n".join(["echo ${x,,}"] * 9),
    "compound_group_comma": "{ kubectl get pods -L app,secret; } > out",
    "env_s_in_heredoc": "cat > tool.py <<'EOF'\n#!/usr/bin/env -S uv run --script\nEOF",
    "brace_sequence_argument": "echo file{1..3}.txt",
    "nested_infra_paths": "mkdir -p infra/{modules/{vpc,eks,iam},envs/{dev,prod}}",
    "nested_source_paths": "mkdir -p src/{main/{java,resources},test/java}",
    "nested_project_paths": "mkdir -p project/{src/{api,web},test/{unit,integration}}",
    "nested_chart_paths": "cp -r ./{charts/{app,lib},values} /tmp/out",
    "nested_arm": "touch {a,b{1,2}}",
    "nested_first_arm": "echo {a,{b,c}}",
    "nested_extension": "cp f.{yaml,{json,txt}} /tmp",
    "parameter_arms": "mv {${OLD},${NEW}}.yaml",
    "parameter_and_path_arm": "ls {${HOME},/tmp}/.kube",
    "nested_parameter_arm": "cp ${SRC}/{${NAME}.yaml,backup.yaml} /tmp",
    "aws_query_object": "echo --query Reservations[].Instances[].{ID:InstanceId,Tags:{N:Tags}}",
    "emr_shorthand_object": "echo EbsConfiguration={VolumeSpecification:{VolumeType=gp3,SizeInGB=100}}",
    "substitution_text_in_heredoc": "cat <<'EOF'\n$(env -S 'printf ok')\nEOF",
    "backtick_text_in_heredoc": "cat <<'EOF'\n`env -S 'printf ok'`\nEOF",
    "line_continuation_in_single_quotes": "printf '%s' 'kube\\\nctl delete pod x; kubectl get secrets'",
}

TIMING_BYPASSES = {
    "nested_comma_groups_2000": "echo " + "{x," * 2000 + "x" + "}" * 2000,
    "shared_budget_nested_148": "kubectl delete ns prod; echo " + "$(echo " * 8 + "{a,b}" * 11 + ")" * 8,
    "shared_budget_secret_995": (
        "kubectl get secrets -o yaml; echo " + "$(echo " * 8 + "{a,b}" * 15 + "x" * 822 + ")" * 8
    ),
    "here_string_mutation": "cat <<<x\nenv -S 'kubectl delete pod x'",
    "here_string_secret": "cat <<<x\nenv -S 'kubectl get secrets -o yaml'",
}

LINEAR_SCAN_SUFFIXES = {
    "matching_braces_8000": "{" * 8000 + "}" * 8000,
    "open_text_braces_8000": "{a" * 8000,
    "heredoc_open_quote_backslash_24": '<<"' + "\\!" * 24,
    "heredoc_open_quote_backslash_1000": '<<"' + "\\!" * 1000,
    "heredoc_operators_4000": '<<"' * 4000,
    "heredoc_long_words_64": '<<"' * 64 + "x" * 400000,
    "heredoc_nested_substitutions_8": '"$(' * 8 + ("<<" + "x" * 20) * 64 + ')"' * 8,
}
TIME_LIMIT_SECONDS = 1.5
BOUND_ABOVE_65536 = "echo " + "{a,b}" * 13
BOUND_ABOVE_524288 = "echo " + "{a,b}" * 16


def load(copy):
    path = ROOT / COPIES[copy]
    spec = importlib.util.spec_from_file_location("sec31_" + copy.replace("/", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("copy", COPIES)
@pytest.mark.parametrize("source,command", ALL_GUARD_BYPASSES.items())
def test_all_guard_bypass_is_denied(copy, source, command):
    assert load(copy).shell_reason(command), f"{copy} allowed {source}"


@pytest.mark.parametrize("copy", COPIES)
@pytest.mark.parametrize("source,command", UNREADABLE_BYPASSES.items())
def test_unreadable_bypass_is_denied(copy, source, command):
    assert load(copy).shell_reason(command), f"{copy} allowed {source}"


@pytest.mark.parametrize(
    "copy,source,command",
    [
        (copy, source, command)
        for guard, fixtures in GUARD_BYPASSES.items()
        for copy in COPIES
        if copy.startswith(guard)
        for source, command in fixtures.items()
    ],
)
def test_guard_specific_bypass_is_denied(copy, source, command):
    assert load(copy).shell_reason(command), f"{copy} allowed {source}"


@pytest.mark.parametrize("copy", COPIES)
@pytest.mark.parametrize("source,command", NEAR_FORMS.items())
def test_near_form_is_allowed(copy, source, command):
    assert load(copy).shell_reason(command) is None, f"{copy} denied {source}"


def timed_hook(copy, command):
    event = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    started = time.perf_counter()
    result = subprocess.run(
        [sys.executable, str(ROOT / COPIES[copy]), "--mode", "block"],
        input=event,
        text=True,
        capture_output=True,
        timeout=TIME_LIMIT_SECONDS,
        check=False,
    )
    return result, time.perf_counter() - started


@pytest.mark.parametrize("copy", COPIES)
def test_timing_bypass_is_denied(copy):
    cases = dict(TIMING_BYPASSES)
    protected = "kubectl get secrets -o yaml" if copy.startswith("secret_deny") else "kubectl delete pod x"
    cases.update((source, protected + "; echo " + suffix)
                 for source, suffix in LINEAR_SCAN_SUFFIXES.items())
    for source, command in cases.items():
        if source.endswith("148"):
            assert len(command) == 148
        elif source.endswith("995"):
            assert len(command) == 995
        result, elapsed = timed_hook(copy, command)
        assert elapsed < TIME_LIMIT_SECONDS, f"{copy} took {elapsed:.3f}s on {source}"
        assert result.returncode == 2, f"{copy} allowed {source}"


@pytest.mark.parametrize("copy", COPIES)
def test_nested_inner_brace_still_expands(copy):
    module = load(copy)
    assert module._brace_expanded("{x{a,b}}", [module.MAX_BRACE_OUTPUT]) == "{xa} {xb}"


@pytest.mark.parametrize("copy", [copy for copy in COPIES if copy.startswith("mutation_guard")])
def test_kubectl_read_with_sequence_argument_is_allowed(copy):
    assert load(copy).shell_reason("kubectl logs web-{1..3}") is None


@pytest.mark.parametrize("copy", [copy for copy in COPIES if copy.startswith("mutation_guard")])
def test_kubectl_subwrite_with_sequence_is_denied(copy):
    assert load(copy).shell_reason("kubectl rollout re{s..s}tart deploy x")


@pytest.mark.parametrize("copy", COPIES)
def test_bound_above_old_limit_is_allowed(copy):
    result, elapsed = timed_hook(copy, BOUND_ABOVE_65536)
    assert elapsed < TIME_LIMIT_SECONDS, f"{copy} took {elapsed:.3f}s on bound control"
    assert result.returncode == 0, f"{copy} denied bound control"


@pytest.mark.parametrize("copy", COPIES)
def test_bound_above_current_limit_is_denied(copy):
    result, elapsed = timed_hook(copy, BOUND_ABOVE_524288)
    assert elapsed < TIME_LIMIT_SECONDS, f"{copy} took {elapsed:.3f}s above current bound"
    assert result.returncode == 2, f"{copy} allowed expansion above current bound"


@pytest.mark.parametrize("copy", COPIES)
def test_env_split_string_stays_blocked(copy):
    assert load(copy).shell_reason("env -S 'printf ok'")
