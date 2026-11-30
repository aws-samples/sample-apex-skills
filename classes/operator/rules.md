# Operator rules

An Operator skill does a task for the user.

- **operator.confirm-before-change**: Before any change to the user's account, cluster or files, show what will change and wait for the user's explicit confirmation, as `apex.read-only-unless-confirmed` says (the exact command and what it changes).
- **operator.typed-input**: Take the task's input in the shape the skill declares, and check it before you start.
- **operator.artifact-checks**: A skill that produces an artifact declares that artifact's checks in its frontmatter, `metadata.apex-artifact-checks` (a list of check ids), and the artifact must pass them before you hand it over. The Stop gate `operator.stop-gate` backs this rule in block mode: before a turn ends it re-runs the declared checks on the files the skill's own check run named, and its switch (`operator_stop_gate` in Claude Code's /config, `CLAUDE_PLUGIN_OPTION_OPERATOR_STOP_GATE` on Codex, the hook's `"enabled"` on Kiro) is off by default.
