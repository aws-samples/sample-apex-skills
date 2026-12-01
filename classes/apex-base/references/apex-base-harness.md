# Harness notes

APEX skills run in several harnesses. They differ in four places: how the user asks for a skill, the ask tool, path variables, and what to do without subagents. This file holds those differences, so a skill's own text stays the same in every harness (rule `apex.harness-notes`).

## How a skill is invoked

| Harness | How the user reaches a skill |
|---|---|
| Claude Code | `/<skill> <request>`, for example `/eks-recon <request>`; the text typed after the command follows the skill as `ARGUMENTS:`. A skill can also load on its own when its description matches. |
| Codex | `$<skill> <request>`, once the skills are copied into a Codex skills folder (the APEX installer does not set this up). |
| Kiro | `/<skill> <request>` in Kiro CLI (tested on 2.35.1, checked on 2026-10-28; 1.27.0 rejected it), or by asking for the skill by name in the chat. |
| AWS DevOps Agent | Through its own skill ports. A zip upload with a `scripts/` folder is rejected; a repository import keeps all files. With Sandbox (preview) enabled, a skill can include executable code the agent runs in the sandbox. |

## Asking the user

Ask with the harness's ask tool where it has one; else ask in plain text (rule `apex.one-way-to-ask`).

| Harness | Ask tool |
|---|---|
| Claude Code | `AskUserQuestion` |
| Codex | `request_user_input` (one to three short questions), in Plan mode only; in Default mode ask in plain text. Source: openai/codex `codex-rs/core/src/tools/handlers/request_user_input_spec.rs` ("This tool is only available in {allowed_modes}") and `codex-rs/protocol/src/config_types.rs` (`allows_request_user_input`: Plan only), checked on 2026-11-16. |
| Kiro | None: Kiro's built-in tools (https://kiro.dev/docs/tools/, checked on 2026-11-16) include no ask tool, so ask in plain text in the chat. |
| AWS DevOps Agent | None a skill can call: ask in plain text in the chat; the agent shows its own clarification options there ("Disambiguation cards in chat", May 13, 2026, https://docs.aws.amazon.com/devopsagent/latest/userguide/whats-new.html, checked on 2026-11-16). A scheduled or event-triggered run has no chat to ask in, so it states what it assumed. |

## Path variables

- Claude Code: `${CLAUDE_SKILL_DIR}` is the installed skill's own folder, for example `${CLAUDE_SKILL_DIR}/references/<file>.md`. It points only at this skill's folder, never at another skill.
- Other harnesses: give paths relative to the skill root, one level deep (`references/<file>.md`), as the Agent Skills format defines file references.
- A hook command runs in the current directory, so a relative path in a hook resolves from there, not from the skill folder.

## Without subagents

When the harness has no subagent (Agent) tool, run the steps inline, one after another, in the same session. A skill that offers a subagent mode names its inline fallback.

## Hooks by harness

APEX ships three opt-in PreToolUse guard hooks and one Stop gate, each off until you flip its switch. This table says which of the three guard hooks block, ask or warn in each harness, and which switch turns each one on.

<!-- APEX_HOOKS_START -->
| Harness | Hook | Blocks, asks or warns | Switch to flip |
|---|---|---|---|
| Claude Code | `advisor.no-side-effects` | Blocks a cloud or cluster write (block mode), by the docs only: no Claude Code plugin hook was run and no block was tested. The hook sets no `onFailure: "block"`, so by the docs a crash or a timeout lets the call go ahead (not tested). | Enable the `apex` plugin (it ships disabled), then turn on `advisor_no_side_effects` in /config (default off). |
| Claude Code | `apex.no-secrets` | Blocks a Kubernetes Secret read through kubectl, helm or the EKS MCP Server (block mode), by the docs only: no Claude Code plugin hook was run and no block was tested. The hook sets no `onFailure: "block"`, so by the docs a crash or a timeout lets the call go ahead (not tested). | Enable the `apex` plugin (it ships disabled), then turn on `apex_no_secrets` in /config (default off). |
| Claude Code | `operator.confirm-before-change` | Asks before a cloud or cluster write (ask mode), by the docs only: no Claude Code plugin hook was run and no ask was tested. The hook sets no `onFailure: "block"`, so by the docs a crash or a timeout lets the call go ahead (not tested). | Enable the `apex` plugin (it ships disabled), then turn on `operator_confirm_before_change` in /config (default off). |
| Codex | `advisor.no-side-effects` | Blocks a cloud or cluster write (block mode), by the docs only: a CLI-installed plugin's hook fired on Codex CLI 0.163.0 with hook trust bypassed, and no block was tested. By the docs a crash lets the call go ahead; a timeout is not tested. | Set `advisor_no_side_effects` as `CLAUDE_PLUGIN_OPTION_ADVISOR_NO_SIDE_EFFECTS=true` in the environment Codex starts with, and trust the hook in /hooks (default off; from Codex 0.164.0 each plugin update needs that trust again, not tested). |
| Codex | `apex.no-secrets` | Blocks a Kubernetes Secret read (block mode), by the docs only: a CLI-installed plugin's hook fired on Codex CLI 0.163.0 with hook trust bypassed, and no block was tested. By the docs a crash lets the call go ahead; a timeout is not tested. | Set `apex_no_secrets` as `CLAUDE_PLUGIN_OPTION_APEX_NO_SECRETS=true` in the environment Codex starts with, and trust the hook in /hooks (default off; from Codex 0.164.0 each plugin update needs that trust again, not tested). |
| Codex | `operator.confirm-before-change` | Blocks a cloud or cluster write, though it ships in ask mode: Codex fails open on an ask, so the script prints none and the hook blocks (read from the class file, not tested). A block on Codex rests on the docs: the plugin hook fired on Codex CLI 0.163.0 with hook trust bypassed, and no block was tested. By the docs a crash lets the call go ahead; a timeout is not tested. | Set `operator_confirm_before_change` as `CLAUDE_PLUGIN_OPTION_OPERATOR_CONFIRM_BEFORE_CHANGE=true` in the environment Codex starts with, and trust the hook in /hooks (default off; from Codex 0.164.0 each plugin update needs that trust again, not tested). |
| Kiro | `advisor.no-side-effects` | Blocks a cloud or cluster write (block mode) in Kiro CLI: on Kiro CLI 3.4.0 headless a `.kiro/hooks/` file hook that exits 2 blocked the call. That test used a test hook, not this one, and ran no interactive session. A crash or a timeout lets the call go ahead (tested, Kiro CLI 3.4.0 headless). | Install with the installer's `--kiro-hooks`, then set this hook's `"enabled"` to `true` in `~/.kiro/hooks/apex-hooks.json` (shipped `false`). |
| Kiro | `apex.no-secrets` | Blocks a Kubernetes Secret read (block mode) in Kiro CLI: on Kiro CLI 3.4.0 headless a `.kiro/hooks/` file hook that exits 2 blocked the call, and both MCP matcher forms blocked an MCP call. That test used a test hook, not this one, and ran no interactive session. A crash or a timeout lets the call go ahead (tested, Kiro CLI 3.4.0 headless). | Install with the installer's `--kiro-hooks`, then set this hook's `"enabled"` to `true` in `~/.kiro/hooks/apex-hooks.json` (shipped `false`). |
| Kiro | `operator.confirm-before-change` | Blocks a cloud or cluster write in Kiro CLI, though it ships in ask mode: Kiro documents an ask only for Kiro CLI 3.4.0 or later and the script prints none, so the hook blocks (read from the class file, not tested). On Kiro CLI 3.4.0 headless a `.kiro/hooks/` file hook that exits 2 blocked the call, with a test hook, not this one. A crash or a timeout lets the call go ahead (tested, Kiro CLI 3.4.0 headless). | Install with the installer's `--kiro-hooks`, then set this hook's `"enabled"` to `true` in `~/.kiro/hooks/apex-hooks.json` (shipped `false`). |
| AWS DevOps Agent | none | No hook surface: the rules hold as written, beside the service's own guards. | None. |
<!-- APEX_HOOKS_END -->

The Stop gate `operator.stop-gate` ships off; no harness test has run it yet.

Source: Security's harness tests, run on 2026-11-17 on Kiro CLI 3.4.0 (headless), Codex CLI 0.163.0 and Claude Code 2.1.326 with test hooks, not the shipped ones; the switches are read from the plugin's `plugin.json`, the Kiro hook file and the installer's README.
