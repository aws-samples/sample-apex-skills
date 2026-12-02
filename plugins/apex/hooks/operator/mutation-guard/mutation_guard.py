#!/usr/bin/env python3
# generated from classes/operator/hooks/mutation-guard/mutation_guard.py, do not edit
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Mutation guard: a PreToolUse hook that stops cloud and cluster writes.

Backs advisor.no-side-effects (--mode block: every write) and
operator.confirm-before-change (--mode ask: the user confirms each write).
Each hook is off until you turn on its option in /config (default off).
Each id has its own switch, the
plugin's userConfig booleans operator_confirm_before_change and
advisor_no_side_effects, default false as each class.yaml `hooks:` entry's
`enabled`; the plugin's hooks.json, which runs this script, comes with the
class sync. A guardrail, not a guarantee: it reads the command text, so a
script, an alias or text built at run time passes. RBAC, the stage helper and the PR merge stay the real gate.

Usage: mutation_guard.py --mode ask|block [--id <class.yaml hooks id>]
       (one PreToolUse event as JSON on stdin)

One script backs two ids, so the command names its id. The off switch is the
environment variable CLAUDE_PLUGIN_OPTION_<KEY>, KEY the --id with every . and
- as _, uppercased (CLAUDE_PLUGIN_OPTION_OPERATOR_CONFIRM_BEFORE_CHANGE,
CLAUDE_PLUGIN_OPTION_ADVISOR_NO_SIDE_EFFECTS; Claude Code exports one per
plugin option). Absent: off. No --id: on. true or false, in any case,
surrounding whitespace stripped: false is off, no decision (exit 0, no output)
whatever the event. Any other value, an empty one included, blocks (exit 2,
one stderr line naming the variable and the value). Codex exports no
CLAUDE_PLUGIN_OPTION_* but gives each hook the environment Codex starts with,
so on Codex a hook runs once its variable is true there
(CLAUDE_PLUGIN_OPTION_ADVISOR_NO_SIDE_EFFECTS=true codex) and the hook is
trusted in Codex's /hooks; ask mode blocks there.

A write is (kubectl, helm and terraform: only the commands listed below are
writes; eksctl and aws: every command but the reads listed):
- kubectl apply, create, delete, edit, patch, replace, set, expose, run, scale,
  autoscale, label, annotate, taint, cordon, uncordon, drain, exec, cp, attach,
  debug; certificate approve|deny; rollout restart|undo|pause|resume; auth
  reconcile; config set, set-cluster, set-context, set-credentials, unset,
  delete-cluster, delete-context, delete-user, rename-context. With
  --dry-run=client or =server it is not a write (the last --dry-run counts).
- helm install, upgrade, uninstall (del, delete, un), rollback, test, push;
  helm --dry-run, --dry-run=client or =server is not a write.
- terraform (not OpenTofu's `tofu`) apply, destroy, import, refresh, taint, untaint, force-unlock, test,
  state mv|push|replace-provider|rm, workspace new|delete.
- eksctl, every command but get, info, version, help and completion.
- aws, every operation but describe-*, list-*, get-*, batch-get-*, search-*,
  lookup-*, wait, help, s3 ls, logs start-query, configure list|get and
  eks update-kubeconfig.
- EKS MCP Server tools by name suffix: manage_k8s_resource (operation not
  read), apply_yaml, manage_eks_stacks (operation not describe),
  add_inline_policy; structured AWS calls (use_aws and MCP tools with
  service_name and operation_name) by the aws rule; a cli_command string as a
  shell command.
`kubectl config use-context` and `aws eks update-kubeconfig` pass: the
kubeconfig setup apex.read-only-unless-confirmed allows.

Output: block is exit 2 with the reason on stderr. Ask prints Claude Code's
permissionDecision "ask" JSON on exit 0, only for an event with
permission_mode and no turn_id (Claude Code's shape). Codex events carry
turn_id, and Codex parses an ask but fails open on it (the tool runs), so the
script prints it no ask. Kiro CLI 3.4.0+ documents an ask decision (JSON on stdout, exit 0), but
no event field tells a Kiro CLI event from a Kiro IDE event, and Kiro IDE
reads only the exit code, where exit 0 lets the call run
(https://kiro.dev/docs/hooks/types.md, read 2026-11-18, page text md5
935594ac4a80154cfe0d2085f57c7bab); so this script prints no Kiro ask, and on
Codex and Kiro ask mode blocks. Unreadable shell text is blocked instead of
guessed. No write gets no decision (exit 0, no output); an event it cannot read
gets no decision too, with nothing on stdout and one stderr line.
"""

import argparse
import json
import os
import re
import shlex
import sys

# --- shared splitter: byte-identical in secret_deny.py and mutation_guard.py ---
MAX_DEPTH = 8
# Largest measured candidate whose worst nested case stays below one second.
MAX_BRACE_OUTPUT = 524288
MAX_BRACE_WORK = 524288
# Most here-document operators read in one command. Everyday commands hold
# far fewer; past it the hook stops reading, so the scan stays bounded.
MAX_HEREDOCS = 64
# Most here-document delimiter text read in one command, so one long
# delimiter word, or many that overlap, cannot slow the hook past its timeout.
MAX_HEREDOC_WORK = 65536
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
BRACE_SEQUENCE = re.compile(r"\{(?:[+-]?\d+\.\.[+-]?\d+|[A-Za-z]\.\.[A-Za-z])(?:\.\.[+-]?\d+)?\}")
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
# Prefix commands dropped before the command word, with their options that take a value.
PREFIXES = {
    "env": {"-u", "--unset", "-C", "--chdir", "-P", "-L", "-U"},
    "sudo": {"-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt", "-C",
             "--close-from", "-D", "--chdir", "-r", "--role", "-t", "--type", "-U",
             "--other-user", "-T", "--command-timeout"},
    "xargs": {"-a", "--arg-file", "-d", "--delimiter", "-E", "-I", "-L", "--max-lines",
              "-n", "--max-args", "-P", "--max-procs", "-s", "--max-chars"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "nohup": set(),
    "time": {"-f", "--format", "-o", "--output"},
    "nice": {"-n", "--adjustment"},
    "command": set(),
    "builtin": set(),
    "exec": {"-a"},
}


def _subst_bodies(text):
    """The bodies of $(...) and `...` in text, so a command inside one is checked too."""
    bodies = []
    i = text.find("$(")
    while i >= 0:
        depth, j = 1, i + 2
        while j < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[j], 0)
            j += 1
        bodies.append(text[i + 2:j - 1] if depth == 0 else text[i + 2:])
        i = text.find("$(", i + 2)
    bodies.extend(re.findall(r"`([^`]*)`", text))
    return bodies


def _tokens(text):
    lex = shlex.shlex(text, posix=True, punctuation_chars=";&|()")
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        return list(lex)
    except ValueError:  # an unclosed quote: split on whitespace instead
        return re.sub(r"[;&|()]", " ; ", text).split()


# Bash punctuation that remains word text when quoted or escaped. It is restored
# only after command splitting, so quoted { } ! retain their provenance too.
MARK = {ord(c): 0xE000 + k for k, c in enumerate(";&|(){}!")}
UNMARK = {v: chr(k) for k, v in MARK.items()}
ANSI_C = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r",
          "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
ANSI_C_NUM = {"x": re.compile("[0-9A-Fa-f]{1,2}"), "u": re.compile("[0-9A-Fa-f]{1,4}"),
              "U": re.compile("[0-9A-Fa-f]{1,8}"), "0": re.compile("[0-7]{1,3}")}
COMPOUND = {"if", "then", "else", "elif", "while", "until", "do", "time", "coproc"}


class Unreadable(Exception):
    """Shell text that the guard intentionally blocks instead of guessing."""


def _ansi_c(body):
    """Decode a Bash ANSI-C quoted body, with non-ASCII represented as non-ASCII."""
    out, k = [], 0
    while k < len(body):
        c, e = body[k], body[k + 1:k + 2]
        k += 2
        if c != "\\" or not e:
            out.append(c)
            k -= 1
        elif e in ANSI_C:
            out.append(ANSI_C[e])
        elif e == "c" and k < len(body):
            out.append("\x7f" if body[k] == "?" else chr(ord(body[k].upper()) & 0x1f))
            k += 1 + (body[k:k + 2] == "\\\\")
        else:
            match = ANSI_C_NUM[e].match(body, k) if e in "xuU" else ANSI_C_NUM["0"].match(body, k - 1)
            if match and e in "xuU":
                value = int(match.group(), 16)
                out.append(chr(value) if value < 0x80 or e == "x" else "" if value > 0x7FFFFFFF else "\ufffd")
                k = match.end()
            elif match:
                out.append(chr(int(match.group(), 8) & 0xFF))
                k = match.end()
            else:
                out.append(c + e)
    return "".join(out).split("\0")[0]


def _quote_end(text, start, quote, escapes):
    j = start
    while j < len(text):
        if escapes and text[j] == "\\":
            j += 2
        elif text[j] == quote:
            return j + 1
        else:
            j += 1
    return len(text) + 1


def _heredoc_word(text, start):
    """Match <<(-?)[ \\t]*WORD at start, as the old regex did, in linear time.

    WORD repeats, first fit wins: a backslash pair (not before a newline), a
    '...' run, a "..." run, or one char that is not whitespace or ;&|().
    A "..." run closes at the first double quote its backslash pairs leave, but
    a backslash pair is taken only while a double quote is still left after it,
    which is the order the old regex's backtracking found.
    Returns (dash, word) or None.
    """
    if not text.startswith("<<", start):
        return None
    last_dq = text.rfind('"')
    if text.startswith("-", start + 2):
        found = _heredoc_word_from(text, start + 3, last_dq)
        if found:
            return "-", found
    found = _heredoc_word_from(text, start + 2, last_dq)
    return ("", found) if found else None


def _heredoc_word_from(text, i, last_dq):
    """The WORD after optional blanks at i, or None when it is empty."""
    n = len(text)
    while i < n and text[i] in " \t":
        i += 1
    word_start = i
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n and text[i + 1] != "\n":
            i += 2
        elif c == "'" and text.find("'", i + 1) >= 0:
            i = text.find("'", i + 1) + 1
        elif c == '"' and last_dq > i:
            k = i + 1
            while text[k] != '"':
                if text[k] == "\\" and text[k + 1] != "\n" and last_dq >= k + 2:
                    k += 2
                else:
                    k += 1
            i = k + 1
        elif not c.isspace() and c not in ";&|()":
            i += 1
        else:
            break
    return text[word_start:i] if i > word_start else None


def _heredoc_at(text, start, budget):
    """Return a here-document delimiter at an unquoted <<, plus its tab rule."""
    found = None if text.startswith("<<<", start) else _heredoc_word(text, start)
    if not found:
        return None
    dash, delimiter_word = found
    budget[1] -= len(delimiter_word)
    if budget[1] < 0:
        raise Unreadable(f"here-document words exceed {MAX_HEREDOC_WORK} characters")
    joined, single_quoted, k = [], False, 0
    while k < len(delimiter_word):
        if not single_quoted and delimiter_word.startswith("\\\n", k):
            k += 2
            continue
        char = delimiter_word[k]
        joined.append(char)
        if char == "'":
            single_quoted = not single_quoted
        elif char == "\\" and not single_quoted and k + 1 < len(delimiter_word):
            k += 1
            joined.append(delimiter_word[k])
        k += 1
    try:
        words = shlex.split("".join(joined), comments=False, posix=True)
    except ValueError:
        return None
    return (words[0], bool(dash)) if len(words) == 1 else None


def _bash_marked(text, substitution_scan=False, heredoc_budget=None):
    """Text after Bash quoting, comments, and here-doc bodies are read."""
    out, pending, j = [], [], 0
    budget = [MAX_HEREDOCS, MAX_HEREDOC_WORK] if heredoc_budget is None else heredoc_budget
    while j < len(text):
        c = text[j]
        if c == "\n" and pending:
            out.append(c)
            j += 1
            for delimiter, strip_tabs in pending:
                while j < len(text):
                    end = text.find("\n", j)
                    end = len(text) if end < 0 else end
                    line = text[j:end]
                    out.append("\n" if end < len(text) else "")
                    j = end + (end < len(text))
                    if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                        break
            pending = []
        elif c == "#" and (not out or out[-1][-1] in " \t\n;&|()"):
            end = text.find("\n", j)
            j = len(text) if end < 0 else end
        elif text.startswith("<<<", j):
            out.append("<<<")
            j += 3
        elif text.startswith("<<", j):
            budget[0] -= 1
            if budget[0] < 0:
                raise Unreadable(f"more than {MAX_HEREDOCS} here-document operators")
            heredoc = _heredoc_at(text, j, budget)
            if heredoc:
                pending.append(heredoc)
            out.append(c)
            j += 1
        elif c == "\\" and text[j + 1:j + 2] == "\n":
            j += 2
        elif c == "\\":
            segment = c + text[j + 1:j + 2].translate(MARK)
            out.append(segment.replace("$", "\ue100") if substitution_scan else segment)
            j += 2
        elif text.startswith("$$", j):
            out.append("$$")
            j += 2
        elif text.startswith('$"', j):
            j += 1
        elif c in "'\"" or text.startswith("$'", j):
            ansi = text.startswith("$'", j)
            quote = text[j + 1] if ansi else c
            end = _quote_end(text, j + 2 if ansi else j + 1, quote, ansi or quote == '"')
            if end > len(text):
                out.append(text[j:])
                break
            if ansi:
                segment = "'" + _ansi_c(text[j + 2:end - 1]).replace("'", "'\"'\"'") + "'"
            else:
                segment = text[j:end]
                if quote == '"':
                    segment = segment.replace("\\\n", "")
            if substitution_scan and quote == "'":
                segment = segment.translate(MARK).replace("$", "\ue100")
            elif not substitution_scan:
                segment = segment.translate(MARK)
            out.append(segment)
            j = end
        else:
            out.append(c)
            j += 1
    return "".join(out)


def _brace_once(word):
    """Return the leftmost comma-brace expansion as (prefix, arms, suffix)."""
    stack, nested = [], None
    for right, char in enumerate(word):
        if char == "{":
            suppressed = bool(stack and stack[-1][2]) or (right > 0 and word[right - 1] == "$")
            stack.append((right, [], suppressed))
        elif char == "," and stack and not stack[-1][2]:
            stack[-1][1].append(right)
        elif char == "}" and stack:
            left, commas, suppressed = stack[-1]
            if not commas and not suppressed:
                continue
            stack.pop()
            if commas and not suppressed:
                boundaries = [left] + commas + [right]
                arms = [word[boundaries[k] + 1:boundaries[k + 1]]
                        for k in range(len(boundaries) - 1)]
                expansion = (word[:left], arms, word[right + 1:])
                if not stack:
                    return expansion
                nested = (left, expansion) if nested is None or left < nested[0] else nested
            elif not stack and nested:
                return nested[1]
    return nested[1] if nested else None


def _brace_expanded(text, budget):
    """Represent unquoted comma braces, charging shared output and work budgets."""
    if len(budget) == 1:
        budget.append(MAX_BRACE_WORK)
    pieces = re.split(r"([ \t\r;&|()]+)", text)
    for k in range(0, len(pieces), 2):
        words, changed = [pieces[k]], False
        while True:
            budget[1] -= sum(map(len, words))
            if budget[1] < 0:
                raise Unreadable(f"brace expansion work exceeds {MAX_BRACE_WORK} characters")
            todo = [(word, _brace_once(word)) for word in words]
            if not any(expansion for _, expansion in todo):
                break
            count = sum(len(expansion[1]) if expansion else 1 for _, expansion in todo)
            size = sum(
                len(prefix) + len(arm) + len(suffix)
                for word, expansion in todo
                for prefix, arms, suffix in [expansion or ("", (word,), "")]
                for arm in arms
            ) + max(0, count - 1)
            if size > budget[0]:
                raise Unreadable(f"brace expansion output exceeds {MAX_BRACE_OUTPUT} characters")
            words = [prefix + arm + suffix
                     for word, expansion in todo
                     for prefix, arms, suffix in ([expansion] if expansion else [("", (word,), "")])
                     for arm in arms]
            changed = True
        if changed:
            size = sum(map(len, words)) + max(0, len(words) - 1)
            budget[0] -= size
            pieces[k] = " ".join(words)
    return "".join(pieces)

def _parts(tokens, reserved=False):
    """Commands in tokens; reserved mode keeps { } ! when they are arguments."""
    part, first = [], True
    for t in tokens:
        if t in ("{", "}", "!") and (first or not reserved) or (t and set(t) <= set(";&|()")):
            if part:
                yield part
            part, first = [], True
        else:
            part.append(t)
            first = first and t in COMPOUND
    if part:
        yield part


def _env_long_option(opt):
    key = opt[2:].partition("=")[0]
    choices = ("unset", "chdir", "split-string", "argv0")
    matches = [choice for choice in choices if choice.startswith(key)]
    return matches[0] if key and len(matches) == 1 else None


def _env_option(part, i, check_env_split):
    """Return the index after one env option and any value it consumes."""
    opt, i = part[i], i + 1
    if opt.startswith("--"):
        name = _env_long_option(opt)
        if check_env_split and name == "split-string":
            raise Unreadable(f"env {opt}")
        if name in ("unset", "chdir", "argv0") and "=" not in opt:
            i += 1
        return i
    chars = opt[1:]
    for k, char in enumerate(chars):
        if check_env_split and char == "S":
            raise Unreadable(f"env {opt}")
        if char in "uCPLUa":
            return i if k + 1 < len(chars) else i + 1
    return i


def _command(part, check_env_split=True):
    """The part's command word (its last path segment) and arguments, prefixes dropped."""
    i = 0
    while i < len(part):
        if ASSIGN.match(part[i]) or not part[i]:
            i += 1
            continue
        name = part[i].rsplit("/", 1)[-1]
        if name in COMPOUND and name not in PREFIXES:
            i += 1
            continue
        if name not in PREFIXES:
            break
        i += 1
        while i < len(part) and part[i].startswith("-") and (part[i] != "-" or name == "env"):
            opt = part[i]
            if opt == "--":
                i += 1
                break
            if name == "env":
                i = _env_option(part, i, check_env_split)
            else:
                i += 1
                if "=" not in opt and opt in PREFIXES[name]:
                    i += 1
        if name == "timeout":
            i += 1  # the duration
    if i >= len(part):
        return None, []
    name = part[i].rsplit("/", 1)[-1]
    if BRACE_SEQUENCE.search(name):
        raise Unreadable("brace sequence in a possible command word")
    return name, part[i + 1:]

def simple_commands(text, depth=0, brace_budget=None, heredoc_budget=None):
    """Yield (command word, arguments) for each simple command in a shell string.

    Splits on ; & | ( ) { } ! and newlines, checks $(...) and backtick bodies, the
    script of bash/sh -c and the text of eval, and drops leading VAR=value words and
    the PREFIXES commands with their options.
    """
    if depth > MAX_DEPTH:
        return
    if brace_budget is None:
        brace_budget = [MAX_BRACE_OUTPUT, MAX_BRACE_WORK]
    if heredoc_budget is None:
        heredoc_budget = [MAX_HEREDOCS, MAX_HEREDOC_WORK]
    shell_text = text
    marked = _bash_marked(shell_text, heredoc_budget=heredoc_budget)
    # The same text again: its here-documents were charged in the pass above.
    for body in _subst_bodies(_bash_marked(shell_text, substitution_scan=True)):
        yield from simple_commands(body, depth + 1, brace_budget, heredoc_budget)
    text = text.replace("\n", " ; ").replace("`", " ; ")
    parts = list(_parts(_tokens(text)))
    marked = marked.replace("\n", " ; ").replace("`", " ; ")
    seen = set(map(tuple, parts))
    for part in _parts(_tokens(_brace_expanded(marked, brace_budget)), reserved=True):
        part = [word.translate(UNMARK) for word in part]
        _command(part)  # env -S is unreadable only in text outside here-doc bodies
        if tuple(part) not in seen:
            seen.add(tuple(part))
            parts.append(part)
    for part in parts:
        word, args = _command(part, check_env_split=False)
        if word is None:
            continue
        if word in SHELLS:
            for k, a in enumerate(args):
                if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", a):
                    if k + 1 < len(args):
                        yield from simple_commands(args[k + 1], depth + 1, brace_budget, heredoc_budget)
                    break
        elif word == "eval":
            yield from simple_commands(" ".join(args), depth + 1, brace_budget, heredoc_budget)
        else:
            yield word, args

def positionals(args, takes_value):
    """The arguments that are not flags, skipping the value of each flag in takes_value."""
    out, i = [], 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            out.extend(args[i:])
            break
        if a.startswith("-") and len(a) > 1:
            if "=" not in a and a in takes_value:
                i += 1
            continue
        if a:
            out.append(a)
    return out


def dry_run(args):
    """The last --dry-run value (client, server, none), "client" for a bare flag, else None.

    The last one counts, as kubectl and helm read a repeated flag."""
    value = None
    for k, a in enumerate(args):
        if a.startswith("--dry-run="):
            value = a.split("=", 1)[1]
        elif a == "--dry-run":
            nxt = args[k + 1] if k + 1 < len(args) else ""
            value = nxt if nxt in ("client", "server", "none") else "client"
    return value


KUBECTL_VALUE_FLAGS = {
    # kubectl options (client v1.33.1)
    "--as", "--as-group", "--as-uid", "--cache-dir", "--certificate-authority",
    "--client-certificate", "--client-key", "--cluster", "--context", "--kubeconfig",
    "--log-flush-frequency", "-n", "--namespace", "--password", "--profile",
    "--profile-output", "--request-timeout", "-s", "--server", "--tls-server-name",
    "--token", "--user", "--username", "-v", "--v", "--vmodule",
    # common subcommand flags
    "-o", "--output", "-l", "--selector", "-f", "--filename", "--field-selector",
    "-L", "--label-columns", "--sort-by", "--template", "-c", "--container", "-k",
    "--kustomize", "--chunk-size", "--raw", "--type", "--timeout", "--for",
}
HELM_VALUE_FLAGS = {
    # helm --help Flags (v3.16.2)
    "--burst-limit", "--kube-apiserver", "--kube-as-group", "--kube-as-user",
    "--kube-ca-file", "--kube-context", "--kube-tls-server-name", "--kube-token",
    "--kubeconfig", "-n", "--namespace", "--qps", "--registry-config",
    "--repository-cache", "--repository-config",
    # common subcommand flags
    "-f", "--values", "--set", "--set-string", "--set-file", "--set-json", "--version",
    "-o", "--output", "--timeout", "--description", "--repo", "--revision", "--max",
    "--filter", "--post-renderer",
}
# --- end of the shared splitter -----------------------------------------------

RULES = {"block": "advisor.no-side-effects", "ask": "operator.confirm-before-change"}

AWS_VALUE_FLAGS = {
    "--region", "--profile", "--output", "--endpoint-url", "--query", "--cli-read-timeout",
    "--cli-connect-timeout", "--ca-bundle", "--color", "--cli-binary-format",
}
AWS_READ_PREFIXES = ("describe", "list", "get", "batchget", "search", "lookup")

KUBECTL_WRITES = {
    "apply", "create", "delete", "edit", "patch", "replace", "set", "expose", "run", "scale",
    "autoscale", "label", "annotate", "taint", "cordon", "uncordon", "drain", "exec", "cp",
    "attach", "debug",
}
KUBECTL_SUB_WRITES = {
    "certificate": {"approve", "deny"},
    "rollout": {"restart", "undo", "pause", "resume"},
    "auth": {"reconcile"},
    "config": {"set", "set-cluster", "set-context", "set-credentials", "unset", "delete-cluster",
               "delete-context", "delete-user", "rename-context"},
}
HELM_WRITES = {"install", "upgrade", "uninstall", "del", "delete", "un", "rollback", "test", "push"}
TERRAFORM_WRITES = {"apply", "destroy", "import", "refresh", "taint", "untaint", "force-unlock", "test"}
TERRAFORM_SUB_WRITES = {"state": {"mv", "push", "replace-provider", "rm"}, "workspace": {"new", "delete"}}
EKSCTL_READS = {"get", "info", "version", "help", "completion"}


def _check_guarded_words(*words):
    if any(BRACE_SEQUENCE.search(word) for word in words):
        raise Unreadable("brace sequence in a guarded verb word")


def kubectl_writes(args):
    pos = positionals(args, KUBECTL_VALUE_FLAGS)
    if not pos or dry_run(args) in ("client", "server"):
        return False
    verb, sub = pos[0], pos[1] if len(pos) > 1 else ""
    _check_guarded_words(verb)
    if verb in KUBECTL_SUB_WRITES:
        _check_guarded_words(sub)
    if verb == "apply" and sub == "view-last-applied":
        return False
    return verb in KUBECTL_WRITES or sub in KUBECTL_SUB_WRITES.get(verb, ())


def helm_writes(args):
    pos = positionals(args, HELM_VALUE_FLAGS)
    if pos:
        _check_guarded_words(pos[0])
    return bool(pos) and pos[0] in HELM_WRITES and dry_run(args) not in ("client", "server")


def terraform_writes(args):
    pos = [a for a in args if not a.startswith("-")]
    if not pos:
        return False
    sub = pos[1] if len(pos) > 1 else ""
    _check_guarded_words(pos[0], sub)
    return pos[0] in TERRAFORM_WRITES or sub in TERRAFORM_SUB_WRITES.get(pos[0], ())


def eksctl_writes(args):
    pos = [a for a in args if not a.startswith("-")]
    if pos:
        _check_guarded_words(pos[0])
    return bool(pos) and pos[0] not in EKSCTL_READS


def aws_op_writes(service, operation):
    """The aws rule on a service and an operation, CLI or structured."""
    op = operation.lower().replace("-", "").replace("_", "")
    service = service.lower()
    if not op or service == "help" or op in ("help", "wait") or op.startswith(AWS_READ_PREFIXES):
        return False
    return (service, op) not in {("s3", "ls"), ("logs", "startquery"), ("configure", "list"),
                                 ("configure", "get"), ("eks", "updatekubeconfig")}


def aws_writes(args):
    pos = positionals(args, AWS_VALUE_FLAGS)
    if pos:
        _check_guarded_words(*pos[:2])
    return len(pos) >= 2 and aws_op_writes(pos[0], pos[1])


TOOLS = {"kubectl": kubectl_writes, "helm": helm_writes, "terraform": terraform_writes,
         "eksctl": eksctl_writes, "aws": aws_writes}


def shell_reason(command):
    try:
        for word, args in simple_commands(command):
            if word in TOOLS and TOOLS[word](args):
                return f"this command changes a cluster or cloud account: {word} " + " ".join(args)
    except Exception as error:
        return f"this command has shell text the hook does not read: {error}"
    return None


def mcp_reason(name, tool_input):
    op = str(tool_input.get("operation", "")).lower()
    if (name.endswith("_manage_k8s_resource") and op != "read") \
            or name.endswith(("_apply_yaml", "_add_inline_policy")) \
            or (name.endswith("_manage_eks_stacks") and op != "describe"):
        return "this MCP call changes a cluster or cloud account: " + name
    service = tool_input.get("service_name") or tool_input.get("service") or tool_input.get("serviceName")
    operation = tool_input.get("operation_name") or tool_input.get("operation") or tool_input.get("operationName")
    if isinstance(service, str) and isinstance(operation, str) and aws_op_writes(service, operation):
        return f"this AWS call changes a cloud account: {service} {operation}"
    if isinstance(tool_input.get("cli_command"), str):
        return shell_reason(tool_input["cli_command"])
    return None


def switch_off(hook_id):
    """True when the hook's switch is absent or reads false; ValueError for any other value."""
    if not hook_id:
        return False
    name = "CLAUDE_PLUGIN_OPTION_" + re.sub(r"[.-]", "_", hook_id).upper()
    value = os.environ.get(name)
    if value is None:
        return True
    if value.strip().lower() == "true":
        return False
    if value.strip().lower() == "false":
        return True
    raise ValueError(f"apex hook: {name} must be true or false, got {value!r}")


def main(argv):
    parser = argparse.ArgumentParser(description="Stop cloud and cluster writes (PreToolUse).")
    parser.add_argument("--mode", choices=["ask", "block"], required=True)
    parser.add_argument("--id")
    args = parser.parse_args(argv)
    try:
        off = switch_off(args.id)
    except ValueError as e:
        sys.stdin.read()
        print(e, file=sys.stderr)
        return 2
    if off:
        sys.stdin.read()
        return 0
    mode = args.mode
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = None
    if not isinstance(event, dict) or not isinstance(event.get("tool_input"), dict):
        print("mutation guard: the event is not a tool call it can read; no decision", file=sys.stderr)
        return 0
    name, tool_input = str(event.get("tool_name") or ""), event["tool_input"]
    if name == "use_aws" or name.startswith("mcp_"):
        reason = mcp_reason(name, tool_input)
    elif isinstance(tool_input.get("command"), str):
        reason = shell_reason(tool_input["command"])
    else:
        reason = None
    if not reason:
        return 0
    text = f"APEX mutation guard ({RULES[mode]}): {reason}."
    if mode == "ask" and "permission_mode" in event and "turn_id" not in event:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "ask",
            "permissionDecisionReason": text + " Confirm only if the user asked for this change."}}))
        return 0
    print(f"Blocked by the {text} Show the user the exact command and what it changes; it runs "
          "only when the user runs it or turns this hook off.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
