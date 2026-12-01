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
    },
}

NEAR_FORMS = {
    "comment_quotes": "printf ok # a real comment with ' and \" quotes",
    "heredoc_body_quotes": "cat <<EOF\na real body with ' and \" quotes\nEOF",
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
}

TIMING_BYPASSES = {
    "shared_budget_nested_148": "kubectl delete ns prod; echo " + "$(echo " * 8 + "{a,b}" * 11 + ")" * 8,
    "shared_budget_secret_995": (
        "kubectl get secrets -o yaml; echo " + "$(echo " * 8 + "{a,b}" * 15 + "x" * 822 + ")" * 8
    ),
    "here_string_mutation": "cat <<<x\nenv -S 'kubectl delete pod x'",
    "here_string_secret": "cat <<<x\nenv -S 'kubectl get secrets -o yaml'",
}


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


@pytest.mark.parametrize("copy", COPIES)
@pytest.mark.parametrize("source,command", TIMING_BYPASSES.items())
def test_timing_bypass_is_denied(copy, source, command):
    assert len(command) == 148 if source.endswith("148") else len(command) == 995 if source.endswith("995") else True
    assert load(copy).shell_reason(command), f"{copy} allowed {source}"


@pytest.mark.parametrize("copy", COPIES)
def test_env_split_string_stays_blocked(copy):
    assert load(copy).shell_reason("env -S 'printf ok'")
