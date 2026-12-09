# How work is done on Kittens

The work itself – epics, stories, tasks, sub-tasks with goal and acceptance criteria – lives in **Jira, project KIT**
(board "KIT board"). This file holds the rules every session follows. Design, decisions, the public-repository rules
and the St. Operators contract: [`MODELER.md`](MODELER.md).

## Structure

- **Epics 1–7** follow the plan in `MODELER.md` (epic 7 "Parts" is optional).
- **Stories** are features; they are split into **sub-tasks** wherever parts can be built in parallel. A small
  feature is a plain **Task**.
- Every issue has: **Goal**, **Acceptance criteria**, **Files** it owns, **Branch**, **Blocked by** (also as Jira
  "blocks" links). A size label says which model it needs:

| Label | Means | Hand it to |
|---|---|---|
| `size-S` | One or two files, the way is clear, a test shows it worked | a fast model (Haiku class) |
| `size-M` | A few files, the way has to be found, new tests needed | a mid model (Sonnet class) |
| `size-L` | Several parts, design choices inside, checks in Blender and the game | a top model (Opus class) |

- Every epic ends with a **"Verify epic N"** task (label `verify`), blocked by all of the epic's stories and tasks.
- **Only one epic's stories and tasks are in the sprint (To Do) at a time.** Tasks and bugs without an epic are the
  exception.

## Working on an issue (one session = one issue)

1. Read `CLAUDE.md`, `MODELER.md`, `CLAUDE.local.md` (if present) and the Jira issue (and its story/epic). Check that
   everything under **Blocked by** is Done. Do only this issue – anything else goes into the PR text.
2. Move the issue to **In Progress**.
3. Work in **your own git worktree** on the issue's branch, cut from an up-to-date `main`:
   `feature/KIT-<n>-<short-name>` (sub-task or task; a story without sub-tasks uses its own key). Never work in
   another session's worktree.
4. **Touch only the files the issue owns.** A file another issue owns needs a change? Stop and say so in the PR text
   instead (or ask the user) – parallel sessions must not collide.
5. Blender/Godot output goes **only into your own temp folder**. Never write into the game project (it is read-only
   for Kittens, except "Save into game" features tested against a temp copy). Machine paths come from
   `modeler.local.json`; never write them into tracked files.
6. Run `tests/run.ps1` and – once it exists (KIT-19) – `check.ps1`. Blender headless:
   `<blender> -b --python-exit-code 1 -P <script> -- <args>`.
7. Commit with the key (`KIT-12: Load project profiles`), `git add <files>` only (never `git add -A`), push the branch,
   open nothing – **the user opens the PR**. Only commit when the user has said so.
8. Move the issue to **In Review**, add a Jira comment: branch, checks run and their result, what changed, what is not
   done or was noticed. Anything the user must click or look at: PowerShell command + what to check.

## Testing an issue (In Review)

A separate session tests it:

1. Check out the issue's branch (own worktree) and look **only at what it brings**: `git diff main...<branch>`.
2. Check every acceptance criterion of the issue – nothing else. Run `tests/run.ps1` and `check.ps1` (once it exists).
3. Result as a Jira comment: each criterion passed/failed with the evidence. Pass → the user merges the PR, the issue
   goes to **Done**. Fail → back to **In Progress** with what is wrong.

## Verifying an epic

The "Verify epic N" task runs on a fresh checkout of `main` after all of the epic's work is merged: all tests,
`check.ps1 -Godot`, every acceptance criterion of the epic's stories together, and step-by-step clicks for the user to
confirm in Blender. Problems become **Bugs** under the epic. This task updates `MODELER.md` → Status.

## Definition of Done (every issue)

- All acceptance criteria hold and the tests pass; `check.ps1` passes (once it exists).
- CI is green (the GitHub Actions test run passes).
- No personal path, name, email, secret or game asset in tracked files.
- `MODELER.md` changed only when a decision or the St. Operators contract changes (Status is written by the
  "Verify epic" task, so parallel branches don't collide).
- Jira comment written as described above.
