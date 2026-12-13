# SPDX-License-Identifier: GPL-2.0-or-later
"""Render the pictures of Kittens' head presets (KIT-69) into this folder.

The pictures are made here, from nothing but Blender: a plain head (a shaped sphere with a nose, on a neck) on a
two-bone stand-in skeleton with an MPFB adult's Head bone. Every preset of ``heads.json`` is put on it with the same
change the Head tool makes (``kittens/tools/person_head.py``), and the head is rendered from the front and from the
side, next to each other, with Cycles on the CPU. No game or MPFB file is used, and no graphics card is needed:
the tests run this script on GitHub's machines, which have none (Workbench and EEVEE cannot render there).

Run it from the repository folder after a preset changed (PowerShell)::

    & <blender.exe> -b --factory-startup --python-exit-code 1 -P kittens\\data\\heads\\make_pictures.py

``-- --out <folder>`` writes the pictures into another folder (the tests use their temp folder).
"""

from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from kittens.tools import person_head  # noqa: E402

SIZE = 128  # pixels, square
SAMPLES = 16  # Cycles samples: enough for a small picture, quick on the CPU
SKIN = (0.82, 0.68, 0.58, 1.0)
HEAD_START = Vector((0.0, -0.023, 1.545))  # where an MPFB adult's Head bone starts (metres)
HEAD_LENGTH = 0.206
NECK_START = Vector((0.0, -0.015, 1.40))
PROFILE_OFFSET = Vector((0.2, 0.0, 0.0))  # where the side view stands, right of the front view


def _arguments() -> Path:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if "--out" in argv:
        return Path(argv[argv.index("--out") + 1])
    return HERE


def _clear() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _skeleton():
    data = bpy.data.armatures.new("heads_rig")
    rig = bpy.data.objects.new("heads_rig", data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    neck = data.edit_bones.new("mixamorig:Neck")
    neck.head, neck.tail = NECK_START, HEAD_START
    head = data.edit_bones.new(person_head.HEAD_BONE)
    head.head, head.tail = HEAD_START, HEAD_START + Vector((0.0, 0.0, HEAD_LENGTH))
    head.parent = neck
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


def _head_mesh():
    """A plain head: an egg narrowing to the jaw, a chin, a nose and brows, on a neck."""
    mesh = bpy.data.meshes.new("heads_model")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=40, radius=1.0)
    centre = Vector((0.0, -0.065, 1.645))
    for vertex in bm.verts:
        x, y, z = vertex.co
        down = max(0.0, -z)  # 0 at the middle, 1 at the bottom
        width = 0.078 * (1.0 - 0.38 * down * down)
        depth = 0.1 * (1.0 - 0.25 * down)
        point = Vector((x * width, y * depth, z * 0.118))
        front = max(0.0, -y)  # the face looks along -Y
        point.y -= 0.022 * front**6 * math.exp(-((z + 0.05) / 0.12) ** 2)  # nose
        point.y -= 0.012 * front**4 * math.exp(-((z - 0.32) / 0.1) ** 2)  # brows
        point.y -= 0.014 * front**3 * math.exp(-((z + 0.82) / 0.12) ** 2)  # chin
        vertex.co = centre + point
    bmesh.ops.create_cone(
        bm, cap_ends=False, segments=32, radius1=0.052, radius2=0.05, depth=0.2,
        matrix=Matrix.Translation((0.0, -0.02, 1.47)),
    )
    bm.to_mesh(mesh)
    bm.free()
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    obj = bpy.data.objects.new("heads_model", mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _stage(target):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = False
    scene.cycles.seed = 0  # the same noise each run: the pictures stay the same
    scene.render.resolution_x = scene.render.resolution_y = SIZE
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.use_stamp = False
    for name in dir(scene.render):  # no file name, date or camera in the PNG: the pictures stay the same each run
        if name.startswith("use_stamp_") and isinstance(getattr(scene.render, name), bool):
            setattr(scene.render, name, False)
    _skin(target)
    _sun(scene, "heads_key", energy=4.0, angle=0.6, rotation=(0.9, 0.2, 0.7))
    _sun(scene, "heads_fill", energy=1.5, angle=1.0, rotation=(-0.6, 0.4, -2.2))
    world = bpy.data.worlds.new("heads_world")
    scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs[0].default_value = (0.8, 0.8, 0.8, 1.0)
    background.inputs[1].default_value = 0.35
    scene.display_settings.display_device = "sRGB"
    scene.view_settings.view_transform = "Standard"

    # The side view: the same mesh once more, turned to show its profile, to the right of the front view.
    profile = bpy.data.objects.new("heads_profile", target.data)
    scene.collection.objects.link(profile)
    profile.rotation_euler = (0.0, 0.0, math.radians(90.0))  # the face looks right
    profile.location = PROFILE_OFFSET

    camera = bpy.data.objects.new("heads_camera", bpy.data.cameras.new("heads_camera"))
    scene.collection.objects.link(camera)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 0.46
    camera.location = Vector((0.13, -2.0, 1.585))
    camera.rotation_euler = (math.radians(90.0), 0.0, 0.0)  # looks along +Y: at the face
    scene.camera = camera


def _skin(target) -> None:
    material = bpy.data.materials.new("heads_skin")
    if material.node_tree is None:
        material.use_nodes = True
    material.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = SKIN
    material.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.6
    target.data.materials.append(material)


def _sun(scene, name: str, energy: float, angle: float, rotation) -> None:
    data = bpy.data.lights.new(name, "SUN")
    data.energy = energy
    data.angle = angle
    light = bpy.data.objects.new(name, data)
    light.rotation_euler = rotation
    scene.collection.objects.link(light)


def _strip_text(path: Path) -> None:
    """Drop the PNG's text chunks: Cycles writes its render times there, which change on every run."""
    data = path.read_bytes()
    kept, i = [data[:8]], 8
    while i < len(data):
        (length,) = struct.unpack(">I", data[i : i + 4])
        chunk = data[i : i + 12 + length]
        if chunk[4:8] not in (b"tEXt", b"iTXt", b"zTXt"):
            kept.append(chunk)
        i += 12 + length
    path.write_bytes(b"".join(kept))


def _shape(model, frame, rest, preset) -> None:
    to_world = model.matrix_world
    for vertex, co in zip(model.data.vertices, rest):
        vertex.co = co + person_head.displacement(frame, preset.shape, to_world @ co)
    model.data.update()


def main() -> None:
    out = _arguments()
    out.mkdir(parents=True, exist_ok=True)
    _clear()
    rig = _skeleton()
    model = _head_mesh()
    _stage(model)
    frame = person_head.head_frame(rig)
    rest = [vertex.co.copy() for vertex in model.data.vertices]
    presets = person_head.load_presets()
    for preset in presets:
        _shape(model, frame, rest, preset)
        picture = out / f"{preset.id}.png"
        bpy.context.scene.render.filepath = str(picture)
        bpy.ops.render.render(write_still=True)
        _strip_text(picture)
        print("WROTE", f"{preset.id}.png")
    print(f"HEAD PICTURES {len(presets)} written")


if __name__ == "__main__":
    main()
