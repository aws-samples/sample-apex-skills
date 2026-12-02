## Summary

<!-- Brief description of what this PR changes. -->

## If this PR adds or changes a skill or a class

- [ ] Walked the new-skill steps in `CONTRIBUTING.md`
- [ ] `skills/<skill>/SKILL.md` present with valid frontmatter
- [ ] `misc/evals/<skill>/triggering.json` authored (≥16 prompts; balanced positives and near-miss negatives)
- [ ] For each neighbour: `misc/evals/<neighbour>/SIBLING_MAP` gained a bullet and its `triggering.json` gained the matching negatives (via `update_sibling_map.py` or hand-edit)
- [ ] For a new skill or a class change: drafted the ADR in `docs/adr/`, the design-doc note when apex-new-skill step 7 calls for one, and the fact check in this PR body
- [ ] Ran the `update-docs` skill (link it by running `node misc/installer/bin/cli.mjs --maintainer --branch main` from a clone of `main`; the installer on `main` leaves it out without `--maintainer`) and committed any resulting changes (regenerated wrappers/manifest, marker-block updates, prose edits)

See [`CONTRIBUTING.md`](../CONTRIBUTING.md) for the full new-skill workflow.
