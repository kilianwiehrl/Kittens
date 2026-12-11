# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the sample game that ships with Kittens (KIT-65).

Run it with Blender:

    blender -b --factory-startup --python-exit-code 1 --python samples/make_samples.py

Every model is made from Blender primitives only; nothing is copied from a game. The script writes each game
``.glb`` into ``samples/example_game/game/example/models/<kind>/`` and each editable ``.blend`` source into
``samples/example_game/sources/``. The monster's walk clip has no mesh of its own: it carries the same two-bone
armature as its base model and one action of its own, the same shape a game uses for animation-only exports.

The models are tiny on purpose (each ``.glb`` well below 100 KB, the whole folder well below 2 MB), so tests,
continuous integration and the guide can use them without a game project and without game assets.
"""

from __future__ import annotations

from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parent / "example_game"
MODELS = ROOT / "game" / "example" / "models"
SOURCES = ROOT / "sources"


def main() -> None:
    """Rebuild every sample model and source."""
    make_watchtower()
    make_worker()
    make_slime()
    make_slime_walk()
    make_training_pistol()
    print(f"Kittens sample game written to {ROOT}")


def _reset() -> None:
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.context.scene.frame_set(1)


def _material(name: str, colour, roughness: float = 0.6, metallic: float = 0.0):
    material = bpy.data.materials.new(name)
    material.diffuse_color = (*colour, 1.0)
    material.roughness = roughness
    material.metallic = metallic
    return material


def _cube(name: str, location, scale, material):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    obj.data.materials.append(material)
    return obj


def _rig(name: str):
    """An armature with two bones, Root and Spine, both 1 m long."""
    bpy.ops.object.armature_add(enter_editmode=True, location=(0, 0, 0))
    rig = bpy.context.object
    rig.name = name
    bones = rig.data.edit_bones
    root = bones[0]
    root.name = "Root"
    root.head = (0, 0, 0)
    root.tail = (0, 0, 1)
    spine = bones.new("Spine")
    spine.head = (0, 0, 1)
    spine.tail = (0, 0, 2)
    spine.parent = root
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


def _action(rig, bone: str, name: str) -> None:
    """Give the rig one action that turns ``bone`` by 45 degrees around X between frames 1 and 10."""
    rig.animation_data_create()
    action = bpy.data.actions.new(name)
    rig.animation_data.action = action
    pose = rig.pose.bones[bone]
    pose.rotation_mode = "QUATERNION"
    pose.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
    pose.keyframe_insert("rotation_quaternion", frame=1)
    pose.rotation_quaternion = (0.9238795, 0.3826834, 0.0, 0.0)
    pose.keyframe_insert("rotation_quaternion", frame=10)
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()


def _save_source(name: str) -> Path:
    """Write the scene (and every action) as the model's ``.blend`` source, without any interface data.

    ``save_as_mainfile`` would also save the window and its file browser, whose default folder is the user's home
    (a personal path in a public repository, KIT-65 review). ``libraries.write`` writes only the data blocks given
    and what they use; opening the file still shows the scene, since Kittens opens sources with ``load_ui=False``.
    """
    target = SOURCES / f"{name}.blend"
    target.parent.mkdir(parents=True, exist_ok=True)
    blocks = {bpy.context.scene, *bpy.data.actions}
    bpy.data.libraries.write(str(target), blocks, fake_user=True, compress=True)
    return target


def _export(name: str, kind: str) -> Path:
    target = MODELS / kind / f"{name}.glb"
    target.parent.mkdir(parents=True, exist_ok=True)
    result = bpy.ops.export_scene.gltf(
        filepath=str(target),
        export_format="GLB",
        use_selection=False,
        use_visible=True,
        export_yup=True,
        export_apply=True,
    )
    assert "FINISHED" in result, result
    return target


def _model(name: str, kind: str) -> None:
    """Save the open scene as the model's ``.blend`` source and export its game ``.glb``."""
    _save_source(name)
    _export(name, kind)


def make_watchtower() -> None:
    """A 2.8 m stone tower with a roof: the buildings model."""
    _reset()
    stone = _material("WatchtowerStone", (0.55, 0.53, 0.5))
    roof = _material("WatchtowerRoof", (0.45, 0.12, 0.1))
    _cube("Base", (0, 0, 0.1), (1.6, 1.6, 0.2), stone)
    _cube("Tower", (0, 0, 1.2), (1.0, 1.0, 2.0), stone)
    bpy.ops.mesh.primitive_cone_add(vertices=8, radius1=1.0, depth=0.6, location=(0, 0, 2.5))
    cone = bpy.context.object
    cone.name = "Roof"
    cone.data.materials.append(roof)
    _model("watchtower", "buildings")


def make_worker() -> None:
    """A blocky 1.7 m person: the people model."""
    _reset()
    cloth = _material("WorkerCloth", (0.2, 0.35, 0.65))
    skin = _material("WorkerSkin", (0.8, 0.6, 0.45))
    _cube("Body", (0, 0, 0.85), (0.5, 0.3, 0.9), cloth)
    _cube("LegLeft", (-0.14, 0, 0.3), (0.16, 0.2, 0.6), cloth)
    _cube("LegRight", (0.14, 0, 0.3), (0.16, 0.2, 0.6), cloth)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=0.22, location=(0, 0, 1.5))
    head = bpy.context.object
    head.name = "Head"
    head.data.materials.append(skin)
    _model("worker", "people")


def make_slime() -> None:
    """A squashed sphere on a two-bone rig: the monster base model with its source."""
    _reset()
    gel = _material("SlimeGel", (0.25, 0.75, 0.35), roughness=0.25)
    rig = _rig("SlimeRig")
    bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=12, radius=0.7, location=(0, 0, 0.55))
    body = bpy.context.object
    body.name = "SlimeBody"
    body.scale = (1.0, 1.0, 0.8)
    body.data.materials.append(gel)
    modifier = body.modifiers.new("Armature", "ARMATURE")
    modifier.object = rig
    group = body.vertex_groups.new(name="Root")
    group.add(range(len(body.data.vertices)), 1.0, "REPLACE")
    body.parent = rig
    _action(rig, "Root", "SlimeBounce")
    bpy.context.view_layer.update()
    _model("slime", "monsters")


def make_slime_walk() -> None:
    """The slime's walk clip: the rig and one action, with no mesh of its own."""
    _reset()
    rig = _rig("SlimeRig")
    _action(rig, "Spine", "SlimeWalk")
    _export("slime_walk", "monsters")


def make_training_pistol() -> None:
    """A small training pistol with Muzzle and Grip markers: the weapons model."""
    _reset()
    metal = _material("PistolMetal", (0.18, 0.19, 0.21), roughness=0.35, metallic=0.8)
    rubber = _material("PistolGrip", (0.1, 0.1, 0.1), roughness=0.8)
    _cube("Slide", (0.02, 0, 0.07), (0.34, 0.1, 0.1), metal)
    _cube("Handgrip", (-0.08, 0, -0.04), (0.1, 0.09, 0.2), rubber)
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.19, 0, 0.07))
    bpy.context.object.name = "Muzzle"
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0, 0, 0))
    bpy.context.object.name = "Grip"
    _model("training_pistol", "weapons")


if __name__ == "__main__":
    main()
