# Kittens

A Blender add-on for making and changing 3D models for games – with the mouse, in one simple side panel.

- **Find** your project's models in a browser with preview pictures and drag them into the scene.
- **Resize** a model on all axes or one, or set its real length in metres.
- **Fit** guns into a character's hands with draggable markers in the aiming pose.
- **Save** what the game needs (`.glb`) together with the editable Blender source (`.blend`).
- Later: swap heads, hair and beards on one body, rig armour to the body, swap parts of guns and swords (optional).

Kittens knows nothing about any one game. Everything game-specific – folders, units and axes, marker names, scripts
to call – lives in a **project profile**. Tools are plug-ins: one Python file each, found automatically.

> **Status:** early version. Installing, opening and saving a model and adding a tool work; the model browser and the
> tools of the later epics are being built (see [`MODELER.md`](MODELER.md)).

## Requirements

- **Blender 5.2** or newer (Kittens is a Blender extension).
- **Windows** with PowerShell for `install.ps1` and `tests\run.ps1`. The add-on itself is plain Blender Python.

## Install

1. Put this folder somewhere you keep code.
2. In that folder, make your local settings file from the example:

   ```powershell
   Copy-Item modeler.local.example.json modeler.local.json
   ```

   Open `modeler.local.json` in a text editor and set at least `"blender"` to your `blender.exe`. `modeler.local.json`
   is git-ignored – machine paths never go into tracked files.
3. Open PowerShell in the folder and install the add-on:

   ```powershell
   .\install.ps1
   ```

   The script builds the extension, installs it into Blender's own user extensions folder, enables it and points its
   **Settings file** preference at this folder's `modeler.local.json`. Running it again updates the installed copy.
   If Blender is not in `modeler.local.json`, name it once:

   ```powershell
   .\install.ps1 -Blender "C:\path\to\blender.exe"
   ```

   (Instead of the file you can set the environment variable `KITTENS_BLENDER` to the `blender.exe` path.)
4. Start Blender (restart it if it was open). Check **Edit → Preferences → Add-ons**: *Kittens* is in the list and
   ticked. Its preferences show the **Settings file** the installer set.

To update after changing the code, run `.\install.ps1` again and restart Blender.

### Settings file

`modeler.local.json` in this folder (or the file named by the environment variable `KITTENS_SETTINGS`, or the
add-on's **Settings file** preference – first match wins):

| Key | What it is |
|---|---|
| `blender` | Path of `blender.exe`, used by `install.ps1` and `tests\run.ps1`. |
| `godot` | Path of the Godot console exe, for the import check after saving (later). |
| `game_project` | Root folder of the game project the active profile works on. |
| `profile` | Id of the active project profile, e.g. `st_operators`. |

No settings file is fine: features that need a path say so instead of guessing.

## Open a model

1. In Blender's 3D viewport, open the sidebar (press **N**) and click the **Kittens** tab.
2. Click **Open Kittens workspace**. This makes a workspace with one big 3D view and the Kittens sidebar; you can also
   reach it from **Window → Kittens workspace**.
3. Press **F3**, type `Open model` and choose it. In the file browser, pick a model of your game project – a `.glb`
   (or `.blend`).
4. What happens: when the active profile knows an editable `.blend` source for that model, the source opens, because
   that is the file you change. Without a source the `.glb` is imported into a **new, unsaved file** with the
   profile's units and axes – so **Ctrl+S** can never overwrite another model by accident.

The sidebar's model list with preview pictures and drag-and-drop comes with the model browser (epic 2); until then the
search menu (`F3`) is the way in.

## Save a model

1. Press **F3**, type `Save model` and choose it.
2. Fill in the operator panel (bottom left):
   - **Folder** – where the files go (for a game model, its `…/models/<kind>/` folder in the project).
   - **Name** – the model name without `.blend`/`.glb`. It defaults to the open file's name; an imported `.glb` has no
     name yet, so type one there.
   - **I edited this by hand** – tick only when you really want to overwrite a model on the profile's protected list
     (St. Operators: the guns in `tools/models/hand_edited.txt`). Without the tick the save is refused and names the
     list.
3. Click **OK**. Kittens writes `<name>.blend` (the source you keep editing) and exports `<name>.glb` (what the game
   loads) into that folder. The glTF export uses +Y up, metres (or the profile's units), visible objects only, applies
   modifiers and keeps the markers (empties such as `Muzzle` and `Grip`) as nodes.
4. Errors – a protected model, an unknown unit, a folder that cannot be written – appear in Blender's status bar and
   name the file or profile.

Saving checks the profile, but it does not click Godot's import yet; that comes later.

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
settings.load(path)                                       # local settings, missing file -> empty
settings.find_file(path)
profiles.list_ids(profiles_dir)                           # profile folder names
profiles.load(profile_id, profiles_dir)                   # one profile.json, checked
registry.discover(tools_dir)                              # (tools, problems) without registering
registry.tools()                                          # the registered tools
registry.sections()                                       # {section: [Tool]} for the panel
open_model.find_source(model_path, profile, settings)     # the model's .blend source or None
open_model.open_model(path, profile, settings)            # opens source or imports the .glb
save_model.is_protected(name, profile, settings)          # on the profile's protected list?
save_model.save_model(target_dir, name=None, *, hand_edited=False, profile=None, settings=None)
workspace.ensure_workspace(context)                       # creates/switches the Kittens workspace
panel.draw_sections(layout, sections)                     # one box per section, big buttons
```

Run the tests (one headless Blender per file, temp folder per file):

```powershell
.\tests\run.ps1
```

Just one file:

```powershell
.\tests\run.ps1 -Filter open
```

Machine paths for the tests come from `modeler.local.json` or `-Blender` / `KITTENS_BLENDER`, same as the installer.

Project profiles live in `kittens/profiles/<id>/profile.json`; the keys and the St. Operators contract are in
[`MODELER.md`](MODELER.md). The add-on's package id is `kittens`, the manifest `kittens/blender_manifest.toml`.

## Contributing

`main` only changes through pull requests. Design, decisions and the plan are in [`MODELER.md`](MODELER.md), how work
is done in [`TASKS.md`](TASKS.md).

## Licence

GPL-2.0-or-later, like Blender itself and most Blender add-ons.
