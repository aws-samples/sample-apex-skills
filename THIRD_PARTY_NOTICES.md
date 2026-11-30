# Third-Party Notices

This repository includes third-party components under their own licenses.

> **If you fork or redistribute this repo**, you are responsible for complying with each third-party component's license terms. This includes keeping LICENSE files intact, providing proper attribution, and marking any modifications you make to the original files. We only sync from upstream — we do not modify third-party content. If you do modify it, Apache 2.0 §4(b) requires you to add prominent notices stating what you changed.

---

## skill-creator

- **Source:** https://github.com/anthropics/skills
- **License:** Apache License 2.0 (see [`skills/skill-creator/LICENSE.txt`](skills/skill-creator/LICENSE.txt))
- **Copyright:** Anthropic
- **How synced:** Via [`misc/sync-skill-creator.sh`](misc/sync-skill-creator.sh) — treats upstream as source of truth. Do not manually edit files under `skills/skill-creator/`.

---

## skill-creator runner copy (misc/evals/scripts/skill_creator/)

- **Source:** the vendored `skills/skill-creator/` above, at upstream sha `e4bb5d960d87126ff3b3a8af1a104b7db67560ba` (its `.vendor-sha` when copied).
- **License:** Apache License 2.0 (see [`misc/evals/scripts/skill_creator/LICENSE.txt`](misc/evals/scripts/skill_creator/LICENSE.txt))
- **Copyright:** Anthropic
- **Files:** `scripts/__init__.py`, `scripts/quick_validate.py`, `scripts/aggregate_benchmark.py`, `scripts/package_skill.py` and `agents/grader.md`, copied once, unchanged, so the four pieces the eval runner uses (the `quick_validate` hygiene check, the benchmark aggregator, the packager and the grader prompt) do not change when a vendor sync updates `skills/skill-creator/`. `run_optimize.py` still runs the vendored `improve_description.py`, so a sync can still change it. The sync does not touch this copy. A change to a copied file is a modification under Apache 2.0 section 4(b): mark the file with a notice of the change and record it here.

---

## terraform-skill

- **Source:** https://github.com/antonbabenko/terraform-skill
- **License:** Apache License 2.0 (see [`skills/terraform-skill/LICENSE`](skills/terraform-skill/LICENSE))
- **Copyright:** Anton Babenko ([terraform-best-practices.com](https://terraform-best-practices.com), [Compliance.tf](https://compliance.tf))
- **Attribution:** Based on terraform-skill by Anton Babenko — https://github.com/antonbabenko/terraform-skill
- **How synced:** Via [`misc/sync-terraform-skill.sh`](misc/sync-terraform-skill.sh) — treats upstream as source of truth. Do not manually edit files under `skills/terraform-skill/`.

---

## dotnet-aws-ecs

- **Source:** https://github.com/adisimon217/sample-appmod-skills
- **License:** MIT License (see [`skills/dotnet-aws-ecs/LICENSE`](skills/dotnet-aws-ecs/LICENSE))
- **Copyright:** Copyright (c) 2026 adisimon217
- **How synced:** Via [`misc/sync-dotnet-aws-ecs-skill.sh`](misc/sync-dotnet-aws-ecs-skill.sh) — treats upstream as source of truth. Do not manually edit files under `skills/dotnet-aws-ecs/`.
