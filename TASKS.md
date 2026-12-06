# Modeler tasks

Small tasks for AI agents (or people). Design, decisions, the public-repo rules and the St. Operators contract:
[`MODELER.md`](MODELER.md) – read it before starting and update its **Status** (and Decisions/contract if they
change) in the same commit.

## Difficulty → which model

| Difficulty | Means | Hand it to |
|---|---|---|
| **S** – small | One file or a small change, the fix is spelled out, a test shows it worked | a fast model (Haiku class) |
| **M** – medium | A few files, the way has to be found, new tests needed | a mid model (Sonnet class) |
| **L** – large | Several parts, design choices inside the task, checks in Blender and the game | a top model (Opus class) |

## Rules for the agent

1. Read `MODELER.md`, `CLAUDE.md` and (if present) `CLAUDE.local.md`. Do only this task – anything else you notice
   goes into your final report.
2. Branch from an up-to-date `main`: the branch in the task (`feature/m-001-short-name`).
3. Machine paths (Blender, the game project, Godot) come from `modeler.local.json` – never write them into tracked
   files. Follow the public repository rules in `MODELER.md`.
4. Don't change the game repository. If a game script needs a change, describe it in your report.
5. Work until every acceptance box holds. From M-002 on, run the acceptance check and give its result. Blender
   headless: `<blender> -b --python-exit-code 1 -P <script> -- <args>`. Anything the user must click or look at: give
   the PowerShell command and say what to check.
6. Tick it off in this file in the same commit: `- [x] **Done** – <date> · <model> · branch <branch> · <checks>` and
   tick the boxes; change nothing else here. Commit with the task id (`M-001: …`), `git add <files>` only (never
   `git add -A`), push the branch, don't merge – the user opens the PR. **Only commit when the user has said so.**
7. Finish with: `M-001 finished. Branch: <branch>. Checks: <result>. What changed: <…>. Not done / noticed: <…>.`
   If you can't finish, write `- [ ] **Blocked** – <why>` under the status and say so.

Order: M-001 → M-002 → M-003, M-004, M-005 (these three in parallel). Characters, armour rigging and parts are written
as tasks after M-005.

---

## Open tasks

### M-001 · Add-on base, workspace and tool registry
- [ ] **Open**
- **Difficulty:** L
- **Branch:** `feature/m-001-modeler-base`
- **Goal:** the add-on installs with one command, opens a simple workspace with one side panel, reads the local
  settings and a project profile, loads tools from a folder by itself, and opens/saves models by the profile's rules.
- **Context:** `MODELER.md` (decisions, public rules, St. Operators contract); in the game project
  `tools/models/README.md` (how models are made and saved, `.glb` + `.blend`); Blender 5.2 add-ons are "extensions"
  (a folder with `blender_manifest.toml`).
- **Do:**
  1. The add-on folder as a Blender extension (working name `modeler`, the public name is still open);
     `install.ps1` installs/updates it. `.gitignore` with `modeler.local.json`, `CLAUDE.local.md`, `reports/`;
     `modeler.local.example.json` (Blender path, Godot path, game project path, active profile).
  2. Profiles: `profiles/<id>/profile.json` (+ optional hooks); write `profiles/st_operators/` from the contract.
  3. Workspace: 3D view, the panel, the asset browser area (filled in M-003); no other editors.
  4. Tool registry: every `tools/*.py` in the add-on with a `TOOL` description (name, panel section,
     operator) shows up in the panel without changes to the core. One example tool: "Frame selected" with a how-to text.
  5. Open: a project `.glb` or its `.blend` source (prefer the source when there is one). Save: write the `.blend` and
     export the `.glb` to the game folder with the contract's units/axes; refuse to overwrite what the profile protects (St. Operators: guns in
     `hand_edited.txt`) unless the user ticks "I edited this by hand".
  6. `README.md`: install, open, save, how to add a tool (for the user and for agents).
- **Acceptance criteria:**
  - [ ] `install.ps1` installs it into Blender 5.2 (path from `modeler.local.json`); a headless test script enables it and lists the example tool.
  - [ ] Open + save of `game/modules/shooter/models/weapons/pistol_45.glb` (its `.blend` source) gives a `.glb` with the
        same size (±1 mm) and markers as before (saved to a temp folder, the game project stays untouched); the Godot
        import of the copy runs without errors.
  - [ ] No personal path or name in any tracked file.
  - [ ] A new tool file dropped into `tools/` appears in the panel after a reload (shown by the test).
- **Out of scope:** the model browser, resize, fitting.

### M-002 · Acceptance check over all project models
- [ ] **Open**
- **Difficulty:** M
- **Needs first:** M-001
- **Branch:** `feature/m-002-modeler-acceptance`
- **Goal:** one command checks that every model of the project still opens and saves unchanged through the modeler
  and imports in Godot – the check every later session runs.
- **Context:** contract in `MODELER.md`; all `.glb` under the game project's `game/modules/*/models/` (from the profile).
- **Do:** `check.ps1` → headless Blender opens each model through the add-on, saves to a temp folder,
  compares size, vertex count, materials, markers/bones and animation count with the original; writes a short report
  (`reports/check-<date>.md`, ignored by git) and exits non-zero on a difference. Option `-Godot` also
  runs the Godot import on the temp copies. Known exceptions go in a list file with a reason.
- **Acceptance criteria:**
  - [ ] Runs over all project models; every failure is fixed or listed with a reason.
  - [ ] A deliberately broken copy (e.g. a scaled gun) makes it fail.
  - [ ] The rules in `TASKS.md` name the command.
  - [ ] The game project is never written to (only temp copies).
- **Out of scope:** fixing models themselves (list them instead).

### M-003 · Model browser with preview pictures
- [ ] **Open**
- **Difficulty:** M
- **Needs first:** M-002
- **Branch:** `feature/m-003-modeler-browser`
- **Goal:** the workspace's asset browser shows every project model with a preview picture, sorted by kind (guns,
  people, armour/gear, monsters, buildings, props …), and dragging one into the 3D view loads it.
- **Context:** Blender's asset browser and catalogs; folders and sources from the contract; gear pieces are separate
  `.glb` files and also live on `person_test`.
- **Do:** a "Refresh library" button builds the catalog from the project folders (new models show up without code
  changes); previews rendered once and cached; drag and drop or double-click opens the model (source when there is one).
- **Acceptance criteria:**
  - [ ] Every model under `game/modules/*/models/` is in the browser under the right kind with a picture.
  - [ ] Adding a new `.glb` and pressing Refresh shows it.
  - [ ] Acceptance check passes.
- **Out of scope:** editing tools.

### M-004 · Resize tool
- [ ] **Open**
- **Difficulty:** S
- **Needs first:** M-002
- **Branch:** `feature/m-004-modeler-resize`
- **Goal:** the user can scale a model in all axes together or one axis alone with the mouse or numbers, and set its
  real length in metres.
- **Context:** tool registry from M-001; a gun's length is also in its item's `look` in `weapons.json` – the tool
  shows a warning with the value to change there (it doesn't edit game data itself unless the user ticks it).
- **Do:** panel section "Size": current width/height/length in cm; uniform %, per-axis %, "set length to … m";
  applies the scale to the mesh (markers keep their meaning, the grip stays at the origin). How-to text in the panel.
- **Acceptance criteria:**
  - [ ] Setting a gun to a new length gives the right size in the saved `.glb`; markers move with it.
  - [ ] One-axis scale changes only that axis.
  - [ ] Acceptance check passes.
- **Out of scope:** parts.

### M-005 · Fit guns into the hands
- [ ] **Open**
- **Difficulty:** L
- **Needs first:** M-002
- **Branch:** `feature/m-005-modeler-hand-fit`
- **Goal:** the user loads a gun, sees it held by the test person in the aiming pose, drags it (or its `Grip` /
  `Support` / `Muzzle` markers) with the mouse until it sits right, and one button saves it into the gun's source,
  model, icon and the game.
- **Context:** this already exists as scripts in the game project – the St. Operators profile calls them: `tools/models/fit_stage.py` / `fit_apply.py` (fitting stage
  and "apply_fits"), `fit_axes.py`, `tools/fit.ps1` + `tools/FIT_GUIDE.md`; markers in the contract. The game always
  holds a gun top up (a turn about the barrel isn't kept).
- **Do:** panel section "Fit in hands": pick a gun → stage with the person in the aiming pose; move/rotate gizmos on
  the gun and markers; "Show walking / reloading" preview with `fit_motion.py`; "Save into game" runs the same path as
  `apply_fits` (gun goes into `hand_edited.txt`). A change needed in the game's scripts goes into the report, not into the game repo.
- **Acceptance criteria:**
  - [ ] A moved gun saves; its new grip/support positions show in the people showcase
        (`res://tools/people_showcase.tscn -- --state=aim --close --weapon=N`, render picture in the report).
  - [ ] `tools/fit.ps1` still works the same.
  - [ ] Acceptance check passes.
- **Out of scope:** armour fitting (comes with step 6).

---

## Done tasks

(Move a task here when its PR is merged.)
