# Modeler – design and status

A Blender add-on that helps make and change 3D models for a game with the mouse: find a model, resize it, fit guns
into the hands, swap heads and hair, rig armour – and save it straight into the game project.

It is built for the game **St. Operators** first (its models are the test and the acceptance criteria), but the
add-on itself stays **generic**: everything game-specific lives in a **project profile** (folders, units, marker names,
scripts to call). This repository **may become public open source** – see "Public repository rules".

**Every session reads this file first.** Decisions and the profile contract are updated in the same commit as the work
that changes them; Status is written by the "Verify epic" tasks. Nothing about the modeler may live only in a chat.
Work: Jira project KIT; how it is done: [`TASKS.md`](TASKS.md).

## Goal (user, 2026-12-06)

- Make the game's models the way the user wants them – all models of the game project serve as tests and acceptance
  criteria.
- Easy with the mouse: turn, move, scale in a Blender-like 3D view and see the result at once.
- The project's models are browsable with preview pictures; drag and drop them into the scene.
- Saves what the game needs (`.glb`) plus the editable Blender source (`.blend`).
- Extendable: more tools and scripts can be added any time without touching the core.

## Decisions

| Date | Decision |
|---|---|
| 2026-12-06 | Built as a **Blender add-on** (Blender 5.2 LTS extension), not a standalone program: Blender gives the 3D view, gizmos, undo, glTF in/out and weight painting. |
| 2026-12-06 | **Own repository**, separate from the game repository. It may become **public open source**. |
| 2026-12-06 | **Project profiles:** the core knows nothing about one game. A profile (a folder with a JSON file and optional Python hooks) says where models, sources and icons are, the units/axes, marker names, which scripts do fitting/rigging. St. Operators is the first profile. |
| 2026-12-06 | Its own simple **workspace** (big buttons in one side panel, short how-to texts, no menus a beginner doesn't need). The user finds plain Blender hard – keep it simple. |
| 2026-12-06 | **Tools are plug-ins:** one Python file per tool in the add-on's `tools/` folder, found automatically. |
| 2026-12-06 | The St. Operators profile **calls the game's existing scripts** (in the game repo's `tools/models/`) instead of copying them. Generic parts may later be rewritten here (clean, own code) so the public add-on works without them. |
| 2026-12-06 | **Mixamo is not automated** (no official API; scripting the website is fragile and against its terms). Rigging is local (Mixamo-style skeleton names, Blender's Rigify). Uploading to Mixamo by hand stays possible. |
| 2026-12-06 | **Parts** (attachment points; swap barrel/stock/trigger/scope, sword guard/pommel) **come later and are optional** – nothing else depends on them. |
| 2026-12-06 | Vehicles: only resize for now (the game has no vehicle system yet). |
| 2026-12-06 | Licence: **GPL-2.0-or-later** (as usual for Blender add-ons that use Blender's Python API). |
| 2026-12-06 | Public name **Kittens**; repository `github.com/kilianwiehrl/Kittens` (public). `main` is protected: changes only through pull requests, no force pushes, no deletion. |
| 2026-12-08 | St. Operators' monster clips are **animation-only exports of their base model's `.blend`**; the profile's `base_rules` map them to it, and a model with neither a source nor a base is a `base.source` difference. |
| 2026-12-13 | **Skin tone** (KIT-73): a tone goes into a toned **copy of the skin's colour picture** (packed into the `.blend`) or, for a skin without a picture, into its base colour – never into a shader factor. A glTF base colour factor above 1 is dropped on export, so a lighter skin would never reach the game. The skin's own picture stays in the file (fake user), so a later tone can be made from it again. The skins to choose from are MPFB's `skins/` assets (`.mhmat` + `.thumb`), put on with `GAMEENGINE` like the game's `mpfb_human.py` does it. |
| 2026-12-11 | Double-click in the Asset Browser is **not supported** (Blender gives add-ons no double-click hook, and dragging an asset only appends it). It is replaced by **both** a right-click entry ("Open model" in `ASSETBROWSER_MT_context_menu`) and a panel button ("Open selected model"), plus drag-and-drop of `.glb` / `.gltf` into the 3D view through a `bpy.types.FileHandler`. The operator has no `UNDO` (it replaces the open file). |
| 2026-12-11 | **User decision – profiles live in both places; the game's own wins.** St. Operators is the main target, but Kittens may serve other games. (1) The St. Operators profile **stays built in** for now (`kittens/profiles/st_operators/`): it holds no game assets, only folder and script patterns. (2) A game may **ship its own profile** in its repository (`<game>/kittens/profile.json`), which wins over a built-in one, so a game needs no Kittens change; profiles get a `format` version, and a game's hook scripts run only after the user allows them (KIT-64). St. Operators' profile can move into the game later without a Kittens change. (3) Kittens ships a neutral **example profile with a self-made sample game**, used by tests, CI and the guide instead of St. Operators where the game's own rules don't matter (KIT-65). |
| 2026-12-11 | **A game's own profile runs no hook scripts unless the user allows that game** (KIT-64). Code from a game repository must never run silently: `<game>/kittens/profile.json` loads with its `hooks` dropped, and the panel says they were skipped, until the user names that game project under "Allowed game project" in the add-on preferences (empty by default). The preference holds **one** game at a time – naming another game withdraws the first. `check.ps1` and scripts run without the add-on's preferences, so they never run a game's hooks. Hooks named by a built-in profile need no permission: that profile is reviewed with Kittens, and the user picked it in the settings. |
| 2026-12-12 | **A gun fit in motion is asked for with the fit copy and the clips** (KIT-33): the tool sends the fitting stage's copy as option `stage` and the motion as option `clips`; the St. Operators hook turns them into `fit_motion.py --stage <blend> --gun <name> [--clips <names>]`. The game's `fit_motion.py` takes that form since GD-59 (merged 2026-12-12), so the button writes `motion_<gun>.png`; a game whose script lacks it reports that script's own error. |
| 2026-12-12 | **Fit hooks are Python functions in the profile's hook file, and game scripts run read-only** (KIT-31). The core calls `fit_stage` / `fit_motion` / `fit_apply` through `kittens/core/hooks.py`; a profile without the hook, or a broken hook, gives a result with a message ("not supported", "failed"), never an exception. A hook file imports nothing from Kittens – the request brings the profile, settings, a temp output folder and `run_blender`. `run_blender` runs a script in a background Blender (`--factory-startup`) through `kittens/core/hook_runner.py`, which sends the script's own output folder to the temp folder and stops it if it writes into the game project (Python file writes, renames and deletes, and Blender saving the open file are watched; renders and exports get an output folder from the hook instead). Only applying a fit with `save=True` (the user saves) may write into the game. |
| 2026-12-12 | **"Show on person" starts the fit with one gun and one click** (KIT-32). The "Fit in hands" box lists the project's guns – the catalog's models that carry the profile's `muzzle` marker – and the button asks the profile's `fit_stage` hook for a fitting stage (built in a temp folder, the game stays read-only). Kittens opens that stage without its interface, hides all other guns and people, and every label, adds the chosen gun's marker empties from its `.glb` (the game's stage script joins the gun and drops them), selects the gun and its markers, and frames the gun, markers and person in the 3D view. A gun the stage does not list is named with the stage's own gun list. The stage is the working file from then on, so opening it replaces the previously open file. To keep a tool a plug-in while it shows fields, `TOOL` may name a `draw(layout)` function (the panel draws it above the button) and a tool module may define `register()` / `unregister()` for its own properties (the Gun list is a scene property). |
| 2026-12-13 | **A fit is made by moving the gun; the hands' place on it is what is saved** (KIT-66). The game reads a gun's new grip and support off where the fists close in the gun's frame. Drag into place (KIT-35) makes the hands follow the Grip and Support markers, so the fit copies that Save into game and Show walking / reloading write **let the hands go** (their "Kittens follow" IK is muted in the copy only; the open stage keeps it): there the fists stand as the stage's pose has them, and a gun moved against them is a new grip. **A Grip or Support marker dragged on its own is refused** with a hint (put it back with Ctrl+Z or Reset to the saved fit, then move the gun): the game takes no marker place, the gun did not move against its `fit_start`, so such a drag would save nothing and say nothing. It is not turned into a gun move, because a marker drag also turns and bends the arm, and the user would get a fit they did not see. A temp copy of the stage is no save of it: Reset keeps the fit of the stage file (Blender runs `save_post` for copies too). |
| 2026-12-13 | **After Save into game the open stage is the new start** (KIT-67). The game's apply moves a saved gun's origin to its new grip and stores that place as `fit_start` – but only in the copy Kittens hands it, so the open stage kept the old start and every further click applied the same move again. After a save that moved a gun, Kittens reads the gun's `fit_start` back from the applied copy and moves the open gun's origin there the same way: the mesh moves back by the same amount and the gun's children (the markers) keep their place, so nothing the user sees moves and the hands keep holding the markers; the drag parts store this as the fit Reset returns to. A second click without a move then changes nothing, and a further move is saved as only that move. The core reads the start from the copy instead of redoing the game's grip rule, so it stays game-neutral; a profile whose apply stores no `fit_start` leaves the stage as it was. The stage file on disk is still written only when the user saves it. |
| 2026-12-13 | **A head is the head and face shape on the same MPFB body** (KIT-69): no separate head mesh, so there is no neck seam and the skeleton is unchanged. |
| 2026-12-13 | Hair is **trimmed for good** to fit under the tightest helmet the person wears, not hidden per helmet, because hiding would need a game change (KIT-71). |
| 2026-12-13 | **A person goes into the game through the profile hook `person_save`** (KIT-74), with the same rules as the fit hooks (no hook: "not supported", a broken hook: "failed", never an exception). The **Save person into game** button (panel box "Person") asks the hook first without `save` – it writes nothing and lists the files – and shows them; on OK it writes a `.blend` copy of the open file (unsaved changes included, the open file stays as it is) and calls the hook with `save=True`. The person's model name is the model Kittens opened, else the open `.blend`. The hook writes the editable source, the `.glb` and a **choices record** (head, hair, beard, skin, eyebrow; null = none) the game's rebuild can read, because the rebuild makes the person anew from MPFB and would otherwise drop what the user chose. The export runs in a background Blender into a temp folder with the game read-only; only a finished export is copied into the game. |
| 2026-12-13 | Facial hair moves with the person's **Head** bone: the Mixamo skeleton has no jaw bone, so KIT-38's "moves with the jaw" means the head (KIT-72). |
| 2026-12-14 | **A game clip is played on the person by each bone's turn away from its rest pose** (KIT-80). The game's clips (Mixamo `.fbx`) and the person (MPFB on the Mixamo skeleton) share bone names and a T-pose, but not how their bones point and roll (up to a full turn apart) nor their size (the clip is in centimetres), so copying a bone's rotation as it is twists the person. Kittens imports the clip, turns every person bone by as much as the clip's bone turns away from its own rest pose (world space), moves the hips up and down by the clip's hips scaled to the person's height (not forwards, so a running person stays in view), writes that into its own action "Kittens clip: <name>" and removes everything the import brought. **Back to rest pose** removes that action, gives the person back its own action (kept by a fake user while the clip plays) and the scene its frame range, frame and frame rate; the person's skeleton and its own actions are never changed. |

## Public repository rules

- **No personal data or machine paths in tracked files.** User name, local paths (Blender, the game folder), accounts
  and preferences go into git-ignored files: `modeler.local.json` (settings the add-on reads) and `CLAUDE.local.md`
  (notes for agents). Tracked files only show examples (`modeler.local.example.json`).
  This includes binaries: a `.blend` saved with its window layout keeps the file browser's folder, so tracked
  `.blend` files are written data-only (`bpy.data.libraries.write`), and `tests/check_private.py` unpacks them and
  checks their text (KIT-65 review, 2026-12-11).
- **No secrets** (API keys, tokens – e.g. of AI model services) anywhere in the repository.
- **No game assets or paid/AI-generated models from the game** in this repository. Tests run against the game project
  named in `modeler.local.json`; the public repo only ships small self-made or CC0 sample models (with their licence
  noted).
- Code written here is original; no code copied from other projects unless its licence allows it and it is credited.

## Plan

| Step | What | Task |
|---|---|---|
| 1 | Base: add-on, workspace, local settings, profiles, tool registry, open/save by the profile's rules | epic 1 (KIT-1) |
| 2 | Acceptance check over all models of the configured project | epic 1 (KIT-1) |
| 3 | Model browser with preview pictures, drag and drop | epic 2 (KIT-2) |
| 4 | Resize: all axes or one, "set real length" | epic 3 (KIT-3) |
| 5 | Fit guns into the hands with draggable markers in the aiming pose | epic 4 (KIT-4) |
| 6 | Characters: swap head, hair, facial hair, skin colour on one body | epic 5 (KIT-5) |
| 7 | Rig armour: fit to the body, move weights, check in poses | epic 6 (KIT-6) |
| 8 | Parts: attachment points, extract / replace / add parts | epic 7 (KIT-7), optional |

Estimate (Opus sessions with the user checking): first useful version (epics 1–4) about 1 week; steps 6 and 7
about 1½–3 weeks more.

## Profile file (`profile.json`)

A profile lives in the game project's own `kittens/profile.json` (it wins) or in `kittens/profiles/<id>/profile.json`
(the built-in fallback; its folder id is what `modeler.local.json` names in `profile` when the game has no profile).
Every load looks for `<game_project>/kittens/profile.json` first. Game paths inside a profile are relative to the
game project and may use globs and `{name}` / `{module}` / `{kind}` / `{id}` placeholders – a profile never holds a
machine path (`load` refuses one).

| Key | Required | Meaning |
|---|---|---|
| `format` | no | Profile format version, default `1`; a higher number needs a newer Kittens |
| `name` | yes | Display name, e.g. "St. Operators" |
| `model_folders` | yes | Folder patterns relative to the game project, e.g. `game/modules/*/models/*` |
| `source_rules` | no | How a model's editable `.blend` is found: list of `{"kinds": [...], "folder": "tools/models/blend/{name}.blend"}`; `kinds` empty means every kind |
| `base_rules` | no | How a clip finds its base model: list of `{"kinds": [...], "suffixes": ["_run", "_idle"]}` – a model named `<base><suffix>` is checked against `<base>`'s source; `kinds` empty means every kind |
| `icon_folder` | no | Pattern for preview pictures |
| `units` | no | Unit of the model data, default `METERS` |
| `up_axis` | no | Axis that is up in the exported `.glb`, default `+Y` |
| `forward_axis` | no | Where a gun's muzzle points in Blender, default `+X` |
| `markers` | no | Role -> empty name, e.g. `{"muzzle": "Muzzle"}` |
| `item_length` | no | Where the game keeps a gun's length: `{"file": "<data file>", "id": "{name}", "key": "look.length"}` – the item whose `"id"` matches, the dotted key inside it; the file may have `//` comments. The Size tool shows the number and writes it only when the user ticks it |
| `protected_list` | no | File listing hand-edited models never to overwrite |
| `clips` | no | Where the game's animation clips are (KIT-80): `{"files": "<folder>/*.fbx", "skip": ["<name>"]}` – `files` a pattern relative to the game project; every `.fbx` / `.glb` / `.gltf` it matches is a clip named after its file, except the file names in `skip`. The **Poses** box lists them and plays one on the person; without the key it says "No clips in this profile." |
| `hooks` | no | Hook name -> script path, relative to the profile's root: the game project for a game profile, the profile folder for a built-in one. Fit hooks (KIT-31): `fit_stage`, `fit_motion`, `fit_apply`; person hook (KIT-74): `person_save` – the file defines a function of that name taking the core's `FitRequest` and returning its `HookResult` (`kittens/core/hooks.py`) |

`format` says which Kittens a profile needs: `1` is the current format, a missing field counts as 1, and a higher
number is refused with "this profile needs a newer Kittens". A game's own profile may name `hooks`, but its scripts
run only when the user allows that game in the add-on preferences (off by default); otherwise the hooks are dropped
and the panel says so.

Unknown keys are kept, not rejected, so a newer profile still loads with an older add-on. A broken file names the
profile and the key in its message (`ProfileError`).

## St. Operators profile – contract with the game

What the profile relies on in the game project (paths relative to the game repository root). If the game changes one
of these, the profile and the model check (`check.ps1`, KIT-9) are updated to match.

- **Profile place and version:** the built-in copy is `kittens/profiles/st_operators/profile.json` with
  `"format": 1`; a game's own `kittens/profile.json` wins. Moving this file into the game is a separate step and
  needs no Kittens change.
- **Model folders:** `game/modules/<module>/models/<kind>/…glb` (shooter kinds: `weapons`, `people`, `monsters`,
  `buildings`, `soldier`, …). Icons: `game/modules/<module>/icons/<kind>/<id>.png`.
- **Editable sources:** `tools/models/blend/<name>.blend` for every kind (weapons, buildings, people, monsters). Every
  model gets a `.blend` + a README how-to; **never overwrite guns listed in `tools/models/hand_edited.txt`**. How
  models are made: `tools/models/README.md` and `tools/models/briefs/`. The monster animation clips
  (`giant_scorpion_aim`, `inugami_run`, …) are the exception: they are exported from their base model's `.blend`
  as armature and one action, with no mesh and no `.blend` of their own, and `base_rules` names their suffixes
  so the check compares each clip's rig and animated bones with the base source; which bones are driven is
  compared, not the motion. `person_test` has neither a source nor a base: it is a `base.source` difference,
  listed in `check/exceptions.txt`.
- **Units and axes:** metres, real size (a tile is 2 m, `module.json` `tileSpacing`); glTF +Y up; a gun's grip is at
  its origin, muzzle forward; obstacles face −Z at the front.
- **Gun markers** (empties in the gun's `.blend`): `Muzzle` (required), `Grip` (at the origin), optional `Support`,
  `Magazine`. A gun's model length is also in its item's `look` in `game/modules/shooter/data/weapons.json`
  (item `"id"` = model name, `look.length` in metres; the file is JSON with `//` comments). The profile names it in
  `item_length`; the Size tool (KIT-24) changes that one number only when the user ticks it.
- **People:** MPFB (MakeHuman) body with the Mixamo skeleton (`mixamorig:*`), `--match-rig` T-pose; clips retarget in
  the game (`game/scripts/Battle/ClipRetarget.cs`). The clips are the Mixamo `.fbx` files in
  `game/modules/shooter/models/soldier/` (`run`, `aim`, `reload`, `walk`, `idle`, …; no crouch clip yet) beside the
  `ybot.fbx` model, which is no clip: the profile's `clips` names that folder and skips `ybot` (KIT-80). Gear goes
  on by slot via `tools/models/fit_gear.py`; fixes are stored in `tools/models/gear_fit.json` and re-applied on every
  rebuild (`tools/models/build_person_test.ps1`).
- **Saving a person** (hook `person_save`, KIT-74, only when the user saves): the person's source goes to
  `tools/models/blend/<name>.blend` (the `source_rules`; pictures packed), its `.glb` to the people model folder
  where it already is (else the first `game/modules/<module>/models/people/`, `shooter` first), exported like
  `fit_gear.py` exports a person (+Y up, modifiers applied, skins, no animations, WEBP pictures), and its choices
  into `tools/models/person_choices.json` – `{"<name>": {"beard", "eyebrow", "hair", "head", "skin"}}`, each an
  MPFB asset name (`head`: a Kittens head preset id) or null, other people's entries kept. The game does not read
  that file yet: `build_person_test.ps1` / `fit_gear.py` must re-apply it (see KIT-74). A saved `person_test` has a
  source, so its `base.source` exception in `check/exceptions.txt` then matches nothing (listed as unused).
- **Existing fit tools to build on:** `tools/models/fit_stage.py` / `fit_apply.py` (fitting stages in
  `tools/models/fit/*.blend`), `fit_axes.py`, `fit_motion.py`, `tools/fit.ps1` (guide: `tools/FIT_GUIDE.md`).
  The profile's fit hooks (`kittens/profiles/st_operators/hooks.py`, KIT-31) call them as they are:
  `fit_stage.py -- guns|armour [--person <blend>] [--frame <n>]` (saves `tools/models/fit/<kind>_fit.blend` – sent
  to a temp folder), `fit_motion.py -- <piece> … --out <folder> [--person <blend>]` for gear pieces, and – for a
  gun fit (KIT-33) – `fit_motion.py --stage <fit.blend> --gun <name> [--clips <names>] --out <folder>`, which shows
  the person in those clips with the stage's gun in the hands (writes `motion_*.png`; the game's `fit_motion.py`
  takes the stage form since GD-59, merged 2026-12-12),
  and `fit_apply.py` run with the stage `.blend` open (writes sources, `.glb`, icons, `weapons.json`,
  `hand_edited.txt`, `gear_fit.json` – only when the user saves). If these arguments or output places change, the
  hooks change with them. The **Show on person** tool (KIT-32) asks `fit_stage` for the guns stage and opens it on
  one gun; it calls a gun a model with the `muzzle` marker, so a gun that is not a weapon item in `weapons.json`
  (e.g. `fn_p90`) is listed but not in the stage, and the tool says so.
- **Godot import** after a change: the Godot console exe (path in `modeler.local.json`) with
  `--headless --path game --import`.
- Item data, numbers and menus stay in the game's data/config – the modeler never hard-codes game content.

## Status

- 2026-12-06: plan, decisions, public rules and the St. Operators contract written; tasks M-001 – M-005 open. Nothing
  built, nothing committed yet (the user commits when ready).
- 2026-12-06: name Kittens and licence chosen; `README.md` and `.gitignore` pushed to `main` as the first commit.
  These docs (`CLAUDE.md`, `MODELER.md`, `TASKS.md`) go in through the first pull request. Work will also be tracked
  as Jira epics/stories (board set up by the user).
- 2026-12-06: work moved to Jira project KIT (`TASKS.md` now holds only the rules): epics KIT-1 – KIT-7 (plan steps
  1+2 → epic 1, steps 3–8 → epics 2–7; epic 7 optional), each ending with a "Verify epic N" task (KIT-46 – KIT-52).
  Stories are split into sub-tasks that own separate files, so sessions can work in parallel; order shown by
  "blocks" links. Epic 1 starts with the skeleton KIT-11, then KIT-12 – KIT-16 and KIT-18 in parallel. Epics 5–7
  have stories only; they are split after epic 4. Sprint 1 holds only epic 1. KIT-26: decide where the St. Operators
  profile lives.
- 2026-12-09: **epic 1 verified on `main`** (KIT-46, `ddf5d64`, fresh clone, Blender 5.2.4, Godot 4.7.2). Works:
  `install.ps1` (Blender from the settings, or found by itself – KIT-56), the Kittens workspace and panel, Open model
  (file browser, `.blend` source first), Save model (`.blend` + `.glb`, protected list, no saving into the game's
  model folders), tools as drop-in files, `tests\run.ps1` (13 files) and `check.ps1 -Godot` (97 St. Operators models,
  1713 checks, Godot imports all copies, a 5 % scaled gun fails; `person_test` is a known exception with a reason).
  The game project stayed untouched. Open: KIT-58 (GitHub shows the licence as "Other" because of the notice above
  the GPL text in `LICENSE`); KIT-53 (tests on GitHub) is not part of epic 1. Not yet: the model browser (epic 2);
  saving straight into the game comes with KIT-34.
- 2026-12-11: **epic 2 automated verification passed on `main`** (KIT-47, `1593d8e`, clean worktree, Blender 5.2.4,
  Godot 4.7.2); the user's confirmation in Blender is pending. The automated checks cover the whole browser:
  **Refresh library** reads the profile's folders, makes a preview picture for each of the 97 St. Operators models
  (animation clips show their base model) and writes the **"Kittens" Asset Browser
  library** with 97 assets under buildings (37), monsters (36), people (6) and weapons (18), each with its kind, its
  picture and its `.glb` path. A warm refresh reuses every picture ("97 models, 0 new"); a new `.glb` appears on the
  next refresh (checked in a temp copy of the game layout, never in the game). The open gestures are covered by the
  tests: right-click "Open model", the panel's "Open selected model", and dragging a `.glb` into the 3D view.
  `tests\run.ps1` passes all 18 files; `check.ps1 -Godot` passes 97 of 97 models (1713 checks, the known `person_test`
  exception) and imports all 97 copies into Godot; the checks wrote only into temp folders, not into the game. The
  clicks for the user to confirm (Refresh library, find a gun, open it) are in KIT-47. Open: the guide with screenshots
  (KIT-63) is not part of this verification.
- 2026-12-12: **epic 3 automated verification passed on `main`** (KIT-48, `273df1a`, clean worktree, Blender 5.2.4,
  Godot 4.7.2); the user's confirmation in Blender is pending. The **Size** tool (KIT-24, panel box "Resize") shows a
  model's width, height and length in cm and scales it on all axes, one axis, or to a real length in metres; the scale
  goes into the mesh about the origin, so the grip stays put and the markers move with the model. Checked on two
  St. Operators guns opened the way the browser opens them (`pistol_45`, `rifle_assault`): set 20 % longer and saved
  to a temp folder, the reopened `.glb` has exactly the new length (25.9 cm, 100.4 cm), the muzzle moved by the same
  factor and the grip stayed at the origin; the window shows the gun's `look.length` in `weapons.json` (0.216 m) and
  the number to set, and writes it only when ticked – it was not ticked, and the game project stayed untouched.
  `tests\run.ps1` passes all 19 files; `check.ps1 -Godot` passes 97 of 97 models (1713 checks, the known
  `person_test` exception) and imports all 97 copies into Godot. No bugs found. Not built: resizing "with the mouse"
  (goal of epic 3, not an acceptance criterion of KIT-24). The clicks for the user to confirm are in KIT-48.
- 2026-12-13: **epic 4 verification on `main` found one bug** (KIT-49, `97ba6d4`, clean worktree, Blender 5.2.4,
  Godot 4.7.2); the epic is not done until **KIT-66** is fixed. `tests\run.ps1` passes all 24 files (351 tests, none
  skipped); `check.ps1 -Godot` passes 97 of 97 models (1713 checks, the known `person_test` exception) and imports
  all 97 copies into Godot. End to end on a **copy** of St. Operators (the game itself stayed untouched): the Gun
  list shows the game's 18 guns; **Show on person** opens `pistol_45` in the fitting stage (171 other objects
  hidden, its markers added); **Show walking / reloading** writes `motion_pistol_45.png`; **Save into game** names
  every file first, writes only that gun's source, `.glb` and icon, and Godot imports the game afterwards. The game's
  own `tools/fit.ps1` path (list, draw, preview a fix, apply it, Godot import) still works the same after a Kittens
  save. **The bug:** after **Drag into place** the right hand follows the Grip marker, so a gun moved 3 cm is saved
  with "grip moved by 0" and the people showcase shows the old grip. The game reads the grip off the fist in the gun's
  frame, and the fit copy keeps the hand's IK. The same move without the tool saves a 3 cm grip change, which the
  showcase (aim) shows. Dragging only the Grip marker saves nothing ("NOTHING MOVED"). Noticed in the game, not
  Kittens: its compiled C# was older than `weapons.json` (the showcase stops on `frag_grenade` until it is built
  again). The split of epics 5 and 6 waits for KIT-66.
- 2026-12-13: **epic 4 verification passed on `main` after KIT-66 and KIT-67** (KIT-49, `62b146d`, clean worktree,
  Blender 5.2.4, Godot 4.7.2); the user's confirmation in Blender is pending. `tests\run.ps1` passes all 24 files
  (359 tests, none skipped); `check.ps1 -Godot` passes 97 of 97 models (1713 checks, the known `person_test`
  exception) and imports all 97 copies into Godot. End to end on a **copy** of St. Operators (the game itself stayed
  untouched, `git status` the same before and after): **Show on person** opens `pistol_45` (171 other objects
  hidden, markers Muzzle, Grip, Magazine); **Drag into place** links one hand; the gun goes 3 cm up; **Show walking /
  reloading** writes `motion_pistol_45.png`; **Save into game** names the five files first and saves "grip moved by
  (-0.005, -0.0, -0.03)" – the KIT-66 bug is gone – and the open stage keeps its hands following; Godot imports the
  game. A **second save without a move** says "NOTHING MOVED" (KIT-67). In the copy only `pistol_45`'s source,
  `.glb` and icon changed (plus Godot's own `.import` files). The people showcase (`--state=aim --hands
  --weapon=9`) shows the pistol about 3 cm higher in the fist than before the save. The game's own `tools/fit.ps1`
  steps (list, draw, preview `up=1`, apply, Godot import) still work after the Kittens save. Noticed in the game, not
  Kittens: its compiled C# must be built again (`dotnet build` in `game/`) before the showcase runs.
