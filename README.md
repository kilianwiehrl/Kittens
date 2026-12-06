# Kittens

A Blender add-on for making and changing 3D models for games – with the mouse, in one simple side panel.

- **Find** your project's models in a browser with preview pictures and drag them into the scene.
- **Resize** a model on all axes or one, or set its real length in metres.
- **Fit** guns into a character's hands with draggable markers in the aiming pose.
- **Save** what the game needs (`.glb`) together with the editable Blender source (`.blend`).
- Later: swap heads, hair and beards on one body, rig armour to the body, swap parts of guns and swords (optional).

Kittens knows nothing about any one game. Everything game-specific – folders, units and axes, marker names, scripts
to call – lives in a **project profile**. Tools are plug-ins: one Python file each, found automatically.

> **Status:** early planning. Nothing to install yet – the first version is being built.

## Requirements

- Blender 5.2 (installed as a Blender extension)

## Contributing

`main` only changes through pull requests. Design, decisions and the plan are in [`MODELER.md`](MODELER.md), open
work in [`TASKS.md`](TASKS.md).

## Licence

GPL-2.0-or-later, like Blender itself and most Blender add-ons.
