# Kittens

![Tests](https://github.com/kilianwiehrl/Kittens/actions/workflows/tests.yml/badge.svg)

A Blender add-on for making and changing 3D models for games – with the mouse, in one simple side panel.

- **Find** your project's models in a browser with preview pictures and drag them into the scene.
- **Resize** a model on all axes or one, or set its real length in metres.
- **Fit** guns into a character's hands with draggable markers in the aiming pose.
- **Save** what the game needs (`.glb`) together with the editable Blender source (`.blend`).
- Later: swap heads, hair and beards on one body, rig armour to the body, swap parts of guns and swords (optional).

Kittens knows nothing about any one game. Everything game-specific – folders, units and axes, marker names, scripts
to call – lives in a **project profile**. Tools are plug-ins: one Python file each, found automatically.

> **Status:** early version. Installing the add-on, the workspace, tools, and opening a model or saving it from the
> Kittens panel work. The model browser (epic 2) adds the model list with previews and drag-and-drop (see
> [`MODELER.md`](MODELER.md)).

## Requirements

- **Blender 5.2** or newer (Kittens is a Blender extension). The installer's search takes only 5.2; name a
  newer Blender with `-Blender`, `KITTENS_BLENDER` or `"blender"`.
- **Windows** with PowerShell for `install.ps1`, `check.ps1` and `tests\run.ps1`. The add-on itself is plain Blender
  Python.

## Install

1. Put this folder somewhere you keep code.
2. In that folder, make your local settings file from the example:

   ```powershell
   Copy-Item modeler.local.example.json modeler.local.json
   ```

   Open `modeler.local.json` in a text editor and set `"blender"` to your `blender.exe` – or make it empty
   (`"blender": ""`) and let `install.ps1` find Blender itself (next step). To work on a game project, also set
   `"game_project"` to its root folder and `"profile"` to the profile's id (St. Operators: `st_operators`),
   replacing the example's placeholder paths (or making them empty) – with an empty profile Kittens opens plain
   `.glb` files and checks no protected list. `modeler.local.json` is git-ignored – machine paths never go into
   tracked files.
3. Open PowerShell in the folder and install the add-on:

   ```powershell
   .\install.ps1
   ```

   The script builds the extension, installs it into Blender's own user extensions folder, enables it and points its
   **Settings file** preference at this folder's `modeler.local.json`. Running it again updates the installed copy.

   Blender comes from `-Blender`, else the environment variable `KITTENS_BLENDER`, else `"blender"` in
   `modeler.local.json`; a path given there is used as given. With none of them the script looks for Blender **5.2**
   by itself, in this order:

   1. the standard install folders – `Program Files\Blender Foundation\Blender 5.2\blender.exe` and Steam's
      `steamapps\common\Blender` in every library it uses;
   2. the program registered for `.blend` files (your Windows file association);
   3. `blender.exe` on `PATH`.

   Only Blender 5.2 counts; of several 5.2 installs it takes the newest. It prints which Blender it uses and where it
   found it. If it finds none – or only another version – it says so and names the three ways to give the path:

   ```powershell
   .\install.ps1 -Blender "C:\path\to\blender.exe"
   ```

   (Or set the environment variable `KITTENS_BLENDER` to the `blender.exe` path, or put `"blender"` into
   `modeler.local.json`.)
4. Start Blender (restart it if it was open). Check **Edit → Preferences → Add-ons**: *Kittens* is in the list and
   ticked. Its preferences show the **Settings file** the installer set.

To update after changing the code, run `.\install.ps1` again and restart Blender.

### Settings file

Kittens looks for the settings file in this order and uses the first one it finds:

1. the path passed to `kittens.core.settings.load(path)` (the tests use this);
2. the environment variable `KITTENS_SETTINGS`;
3. the add-on's **Settings file** preference – `install.ps1` sets it to this folder's `modeler.local.json`;
4. `modeler.local.json` in this folder, when Kittens runs from its source (the tests).

Usually that is `modeler.local.json` in this folder. Its keys:

| Key | What it is |
|---|---|
| `blender` | Path of `blender.exe` for `install.ps1` and `tests\run.ps1`; empty lets `install.ps1` search. |
| `godot` | Path of the Godot console exe; `check.ps1 -Godot` imports the saved copies with it. |
| `game_project` | Root folder of the game project the active profile works on. |
| `profile` | Id of the built-in project profile, e.g. `st_operators`; used when the game has no `kittens/profile.json`. |

`game_project` and `profile` together make the profile features work: the `.blend` source lookup and the protected
list. A game project with its own `kittens/profile.json` needs only `game_project`; that profile wins. Empty values
switch the features off silently.

With no settings file at all the add-on still opens models in metres and +Y up, without a source, and saves without
the protected-list check. `install.ps1` finds Blender by itself when the file has no `"blender"`; `tests\run.ps1`
stops with an error instead, so a test run always uses the Blender you named.

## Try it without a game

This repository ships a tiny sample game in `samples/example_game` and the built-in `example` profile, so you can try
Kittens without your own project:

1. In `modeler.local.json`, set `"game_project"` to the **full path** of this repository's `samples/example_game` folder
   and `"profile"` to `"example"`.
2. In Blender's Kittens sidebar, click **Refresh library** in the **Library** box.

The browser then shows the sample models – a building, a person, a weapon and a monster – plus the monster's walk
clip, which shows its base model. Use your own `game_project` and `profile` again to work on your game.

## Open a model

1. In Blender's 3D viewport, open the sidebar (press **N**) and click the **Kittens** tab.
2. Click **Open Kittens workspace** – one big 3D view with the Kittens sidebar (or **Window → Kittens workspace**).
3. Click **Open model** in the **Open model** box, or press **F3**, type `Open model` and pick it.
4. Blender's file browser opens. It lists only `.glb` and `.blend` model files, plus the folders to reach them, and
   starts in your game project's model folder when the settings name a game project and a profile (its own or a
   built-in one; St. Operators: `game/modules`). Pick the model and click **Open model** in the browser.
5. What happens: when the active profile knows an editable `.blend` source for that model, the source opens, because
   that is the file you change. Without a source the `.glb` is imported into a **new, unsaved file**, scaled to the
   profile's units – so **Ctrl+S** can never overwrite another model by accident. Cancelling the browser changes
   nothing; a profile that asks for another up axis than +Y stops with an error in Blender's status bar instead of
   opening a model lying on its side.

## Save a model

1. Open the model you want to save – from a fresh Blender the save would write the start-up cube.
2. Press **Shift+F4** to turn the 3D view into Blender's Python console.
3. Type this line with a folder of your own and a model name, then press **Enter**:

   ```python
   bpy.ops.kittens.save_model(target_dir=r"C:\path\to\my_models", name="pistol_test")
   ```

   - `target_dir` – the folder **both** files are written into. Kittens always puts the `.blend` and the `.glb` in
     this one folder; use a folder of your own. Saving straight into a game project's own layout comes with **Save
     into game** (KIT-34).
   - `name` – the model name without `.blend`/`.glb`. Without `name` the open file's name is used, and an imported
     `.glb` has none, so give one.
   - `hand_edited=True` – only for deliberately replacing a model on the profile's protected list (St. Operators: the
     guns in `tools/models/hand_edited.txt`). Without it such a save is refused and names the list.
4. Press **Shift+F5** to get the 3D view back.

Kittens writes `<name>.blend` (the source you keep editing) and `<name>.glb` (what the game loads) into that folder.
The glTF export is always +Y up and in metres – a profile in centimetres or millimetres is converted for you – and
writes visible objects only, with modifiers applied and the markers (empties such as `Muzzle` and `Grip`) kept as
nodes. Errors – a protected model, an unknown unit, a folder that cannot be written – appear in the console and name
the file or profile.

For St. Operators, the editable gun sources belong in the game project's `tools/models/blend/` folder; until **Save into
game** (KIT-34) exists, move the `.blend` there yourself.

> The Kittens panel's **Save model** box does the same with clicks: pick a folder, type a name, tick **I edited this
> by hand** only for a protected model, and click **Save model**. The console steps above stay for scripts.

## Resize a model

1. Open the model, and make sure you are in **Object Mode** (the menu at the top left of the 3D view; **Tab**
   switches).
2. In the Kittens sidebar, find the **Resize** box and click **Size**. A small window shows the model's width, height
   and length in cm.
3. Pick how:
   - **All axes** – a percentage for the whole model (150 % is half as big again, 50 % half the size);
   - **One axis** – X, Y or Z (each is named by what it changes, e.g. "X – length") and a percentage;
   - **Set length** – the real length in metres, end to end; the model keeps its proportions.

   The **After** line shows the new size before anything changes.
4. Click **Resize**. **Ctrl+Z** undoes it.
5. Save the model (see above).

The model is scaled around the origin, where a gun's grip sits: the grip stays put and the markers (`Muzzle`, …) move
with the model. The scale goes into the mesh, so the saved `.glb` has the new size. A rigged or animated model is
scaled on all axes only.

**Guns:** when the profile names where the game keeps a gun's length (`item_length`; St. Operators: the gun's
`look.length` in `weapons.json`), the window shows the number there and the one to set. Tick **Also write it into the
game data** to change it; without the tick the game's files are not touched.

## Fit a gun into the hands

This needs a game project and a profile whose fitting-stage hook exists (St. Operators' built-in profile). The sample
`example` profile has no hook, so it can list its pistol but not show it.

1. In the Kittens sidebar, find the **Fit in hands** box and pick a gun in the **Gun** list. The list holds the
   project's models that carry the profile's muzzle marker (`Muzzle`), so it needs `game_project` and a profile.
2. Click **Show on person**. The game's own `fit_stage` script builds the fitting stage in a temp folder – the game
   project is only read – and Kittens opens it. Opening it replaces the file that is open in Blender, so save that
   file first if you still need it.
3. The stage opens with the chosen gun, its `Muzzle` / `Grip` / `Support` / `Magazine` markers and the test person in
   the aiming pose; all other guns and people, and the labels, are hidden, and the view is framed on them. The
   markers are added from the gun's `.glb`, because the game's stage script drops them.
4. Move the gun with **G** and turn it with **R**. The stage is a temp file, and the game is still unchanged. To keep
   the fit, run the stage's `apply_fits` script (Scripting tab) or use the game's `tools/fit.ps1` as before; Kittens'
   own **Save into game** button comes with KIT-34.

## Check every model

The check opens, saves and compares every model of the active profile – a quick test that a change to the add-on or
to a model did not break it:

```powershell
.\check.ps1
```

It starts headless Blender, opens every `.glb` in the profile's model folders (through its `.blend` source when the
profile names one), saves a copy into the system temp folder, opens the copy again and compares it with the original:
size, vertices, triangles, materials, markers, bones and animations. With a source, the game's own `.glb` is compared
with that source for size, markers and bones only – the game build may bake its mesh and materials on purpose. A clip
with no source of its own is compared with its base model's source. The game project is only read – the copies go to
the temp folder, which is deleted after the run.

The check needs `game_project` and a profile: the game's own `kittens/profile.json` or `profile` for a built-in one.

| Command | What it does |
|---|---|
| `.\check.ps1` | Checks every model of the profile in `modeler.local.json`. |
| `.\check.ps1 -Godot` | Also imports the saved copies in a temporary Godot project, to prove that Godot can load them. |
| `.\check.ps1 -Filter pistol_45` | Checks only the models whose id contains the text (case-insensitive). |
| `.\check.ps1 -Settings C:\path\to\other-settings.json` | Reads another settings file – for a second game project. A named file must exist. |

Blender comes from `-Blender`, else `KITTENS_BLENDER`, else `blender` in the settings file, else the same search as
`install.ps1`. `-Godot` takes the Godot console from `godot` in the settings file.

The run writes two files into `reports\`, which is git-ignored:

- `reports\check-<date>.md` – the readable report: totals, then one line per difference, with the reason for a known
  one. The date is UTC.
- `reports\check-results.json` – the same results for scripts.

The exit code says what happened:

- `0` – every model matches, or only known exceptions remain;
- `1` – a model differs, or Blender or the settings cannot be used, or a settings file named with `-Settings` does
  not exist;
- `2` – the check cannot start: no profile, no game project, no model matching the filter, or a broken exceptions
  list.

### Known exceptions

A difference that is understood and accepted goes into `check/exceptions.txt`, one line per exception, three fields
separated by `|`:

```text
model | check | reason
```

The model and the check must match the report row exactly; the reason is required – an entry without a reason stops
the check. Blank lines and lines starting with `#` are skipped. A listed difference still appears in the report, ends
with `known: <reason>` and does not fail the run. The file ships one entry: `shooter/people/person_test` has neither
a `.blend` nor a base model, so the check cannot compare it with anything.

An entry that matched no difference in a full run is listed under "Unused exceptions" in the report and printed as
a warning, with its line number: remove it once its problem is fixed, or it would hide that problem if it came
back. The warning does not change the exit code. A run with `-Filter` does not judge the list, and a run without
`-Godot` skips the Godot entries (`godot`, `godot.import`).

## Add a tool

A tool is one Python file in `kittens/tools/`. It defines a Blender operator and a `TOOL` dict that tells the panel
where the button goes:

1. Create `kittens/tools/hello_selected.py`:

   ```python
   # SPDX-License-Identifier: GPL-2.0-or-later
   """Example tool: say hello to the selected part."""

   import bpy


   class KITTENS_OT_hello_selected(bpy.types.Operator):
       """Say hello to the selected part"""

       bl_idname = "kittens.hello_selected"
       bl_label = "Hello selected"

       def execute(self, context):
           if not context.selected_objects:
               self.report({"WARNING"}, "Select a part first.")
               return {"CANCELLED"}
           self.report({"INFO"}, f"Hello {context.selected_objects[0].name}!")
           return {"FINISHED"}


   TOOL = {
       "name": "Hello selected",
       "section": "Examples",
       "operator": KITTENS_OT_hello_selected,
       "how_to": "Click a part in the 3D view, then this button.",
   }
   ```

   The four keys are required and must be non-empty text / an operator class:
   `name` (button text), `section` (panel box), `operator` (a `bpy.types.Operator` subclass with a `kittens.…`
   `bl_idname`), `how_to` (the short help under the button).

   Two optional things make a tool that needs more than a button: `TOOL["draw"]` is a `draw(layout)` function the
   panel calls above the button (so the tool draws its own fields), and the file may define `register()` and
   `unregister()` for properties of its own. Kittens calls them once when it registers the tool and once when it
   removes it again; a tool whose `register()` fails is skipped with a message like any other broken tool.
2. Reinstall so Blender gets the new file, then restart Blender:

   ```powershell
   .\install.ps1
   ```

3. In the Kittens sidebar, the button appears in a box named after its `section`, with the how-to text underneath.
   No other file needs a change – that is what "tools are plug-ins" means.

A broken tool file never stops the add-on: Kittens prints `Kittens: skipped tool file …` with the reason in the
console (**Window → Toggle System Console**) and loads the other tools. `kittens/tools/frame_selected.py` is the
complete example that ships.

## For developers

The functions another issue or a tool may call. Their **parameter names are the contract** – tests in
`tests/test_skeleton.py` fail if a signature changes:

```python
settings.load(path)  # settings for one file
settings.find_file(path)
profiles.list_ids(profiles_dir)  # profile folder names
profiles.load(profile_id, profiles_dir)  # one built-in profile.json, checked
profiles.load_active(settings)  # the game's own profile first, else the built-in one
registry.discover(tools_dir)  # (tools, problems) without registering
registry.tools()  # the registered tools
registry.sections()  # {section: [Tool]} for the panel
open_model.find_source(model_path, profile, settings)  # the model's .blend source or None
open_model.open_model(path, profile, settings)  # opens source or imports the .glb
open_model.start_folder(settings)  # folder the Open model browser starts in
save_model.is_protected(name, profile, settings)  # on the profile's protected list?
save_model.save_model(target_dir, name=None, *, hand_edited=False, profile=None, settings=None)
workspace.ensure_workspace(context)  # creates/switches the Kittens workspace
panel.draw_sections(layout, sections)  # one box per section, big buttons
```

`settings.load()` returns empty settings when no settings file is found; a path that is named but missing raises
`SettingsError`.

`find_blender.ps1` is the installer's side: `Resolve-KittensBlender` is what `install.ps1` calls, and
`Find-Blender52` takes the folders, the `.blend` command line and the `PATH` folders as parameters, so
`tests/test_find_blender.py` runs the search against a fake tree without a Blender install.

Run the tests (one headless Blender per file, temp folder per file):

```powershell
.\tests\run.ps1
```

Just one file:

```powershell
.\tests\run.ps1 -Filter open
```

Machine paths for the tests come from `modeler.local.json` or `-Blender` / `KITTENS_BLENDER`; unlike `install.ps1`
the runner does not search, so a test run never picks a Blender you did not name.

Project profiles live in the game project's own `kittens/profile.json` (it wins) or in
`kittens/profiles/<id>/profile.json`; the keys and the St. Operators contract are in [`MODELER.md`](MODELER.md).
The add-on's package id is `kittens`, the manifest `kittens/blender_manifest.toml`.

## Contributing

`main` only changes through pull requests. Design, decisions and the plan are in [`MODELER.md`](MODELER.md), how work
is done in [`TASKS.md`](TASKS.md).

## Licence

GPL-2.0-or-later, like Blender itself and most Blender add-ons: you may use, change and share Kittens under
version 2 of the GNU General Public License or any later version. The full licence text is in
[`LICENSE`](LICENSE).
