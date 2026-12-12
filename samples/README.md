# Sample game

A tiny game layout for trying Kittens, its tests and continuous integration without St. Operators or any other
game project. It belongs to the built-in `example` profile (`kittens/profiles/example/profile.json`).

```
example_game/
  game/example/models/buildings/watchtower.glb
  game/example/models/monsters/slime.glb
  game/example/models/monsters/slime_walk.glb   animation-only clip of slime
  game/example/models/people/worker.glb
  game/example/models/weapons/training_pistol.glb   with Muzzle and Grip markers
  sources/*.blend                                  the editable sources
  hand_edited.txt                                  training_pistol is protected
```

## How they were made

Every model is self-made from Blender primitives – cubes, a cone, a UV sphere, two-bone armatures and two
short actions. Nothing comes from a game, from a store or from an AI model service. `samples/make_samples.py`
rebuilds every model and its `.blend` source with Blender (`hand_edited.txt` is written by hand):

```powershell
& "C:\path\to\blender.exe" -b --factory-startup --python-exit-code 1 --python samples\make_samples.py
```

The sources are written with `bpy.data.libraries.write`, so they hold the scene and its data but no window layout:
a normal save would also store the file browser's last folder, which is a path on the machine that built them.
`tests/check_private.py` unpacks every tracked `.blend` and fails on a home folder path in one.

The folder is kept tiny on purpose: each `.glb` is well below 100 KB and the whole folder is well below 2 MB.
The monster clip has its base model's two-bone armature, one action of its own and no mesh, so the model
browser shows the base model as its stand-in. The layout is defined by the `example` profile (`model_folders`
and `source_rules`) and written by the generator.

## Licence

The sample game is part of Kittens and uses the same licence: GPL-2.0-or-later (see `LICENSE` at the repository
root). You may use, change and share it under version 2 of the GNU General Public License or any later version.
