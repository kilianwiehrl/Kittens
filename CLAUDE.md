# CLAUDE.md – Modeler

A Blender add-on for making and changing game models. **This repository may become public open source.**

- Read [`MODELER.md`](MODELER.md) first (goal, decisions, public repository rules, plan, the St. Operators profile
  contract, status) and keep its decisions and contract up to date in the same commit as your work.
- Work comes from Jira project KIT (one issue per session and branch, `feature/KIT-<n>-<name>`); follow the rules
  in [`TASKS.md`](TASKS.md) (worktrees, owned files, testing, Definition of Done).
- If `CLAUDE.local.md` exists, read it too (machine paths and personal notes – never copy them into tracked files).
- Machine paths (Blender, Godot, the game project) come from `modeler.local.json` (git-ignored); tracked files only
  have `modeler.local.example.json`.
- No secrets, no personal data, no game assets in tracked files.
- The game project is read-only for this repository's work; changes the game needs go into the report.
- Blender add-on code: Python for Blender 5.2 (extension with `blender_manifest.toml`). Test headless with
  `<blender> -b --python-exit-code 1 -P <script> -- <args>`.
