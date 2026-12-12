# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-14: every tools/*.py with a TOOL is found and registered, broken files are skipped with a message."""

import contextlib
import importlib
import io
import shutil
import sys
import types
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

registry = importlib.import_module("kittens.core.registry")
FRAME_CLASS = "KITTENS_OT_frame_selected"


def _tool_source(
    class_name, idname, name, section="Tests", how_to="Click a part, then this button.", options="REGISTER"
):
    """Python source of a complete tool file, the way a user would write one."""
    return f'''# SPDX-License-Identifier: GPL-2.0-or-later
"""A tool written by the KIT-14 test."""
import bpy


class {class_name}(bpy.types.Operator):
    """A test tool"""

    bl_idname = "{idname}"
    bl_label = "{name}"
    bl_options = {{"{options}"}}

    def execute(self, context):
        return {{"FINISHED"}}


TOOL = {{
    "name": "{name}",
    "section": "{section}",
    "operator": {class_name},
    "how_to": "{how_to}",
}}
'''


def _write(folder, file_name, source):
    """Write one tool file and return its path and the module name the registry will import it under."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / file_name
    path.write_text(source, encoding="utf-8")
    return path, f"{registry.TOOLS_PACKAGE}.{path.stem}"


def _temp_tools(extra=()):
    """A copy of the shipped tools folder in the test's temp folder, plus the ``(file name, source)`` files in extra.

    Tests point ``registry.TOOLS_DIR`` here, so they never write into the repository's own ``kittens/tools/``.
    """
    folder = helpers.temp_dir() / "tools"
    folder.mkdir(parents=True, exist_ok=True)
    for source in registry.TOOLS_DIR.glob("*.py"):
        shutil.copyfile(source, folder / source.name)
    for file_name, source in extra:
        (folder / file_name).write_text(source, encoding="utf-8")
    return folder


@contextlib.contextmanager
def _tools_dir(folder):
    """Point the registry's default tools folder at ``folder`` (a test temp copy) and restore it afterwards."""
    real = registry.TOOLS_DIR
    registry.TOOLS_DIR = folder
    try:
        yield folder
    finally:
        registry.TOOLS_DIR = real


def _forget(module_names):
    """Remove the tool modules a test imported from ``sys.modules``, so a later test starts clean."""
    for module_name in module_names:
        sys.modules.pop(module_name, None)


def test_frame_selected_is_shipped_with_a_how_to_text():
    found, problems = registry.discover()
    assert problems == [], problems
    by_name = {tool.name: tool for tool in found}
    assert "Frame selected" in by_name, sorted(by_name)
    tool = by_name["Frame selected"]
    assert tool.section == "View", tool.section
    assert tool.module == "frame_selected", tool.module
    assert tool.operator.bl_idname == "kittens.frame_selected", tool.operator.bl_idname
    assert tool.how_to.strip(), "the example tool needs a how-to text"


def test_register_lists_registers_and_unregisters_the_tool():
    kittens = helpers.kittens()
    kittens.register()
    try:
        frame = [tool for tool in registry.tools() if tool.name == "Frame selected"]
        assert len(frame) == 1, [tool.name for tool in registry.tools()]
        assert registry.sections().get("View") == frame, registry.sections()
        assert hasattr(bpy.types, FRAME_CLASS), "the tool's operator is not registered"
        bpy.ops.mesh.primitive_cube_add()
        assert bpy.ops.kittens.frame_selected() == {"FINISHED"}, "Frame selected must zoom to the selected part"
        bpy.ops.object.select_all(action="DESELECT")
        assert bpy.ops.kittens.frame_selected() == {"CANCELLED"}, "without a selection it must not fail"
    finally:
        bpy.ops.object.select_all(action="DESELECT")
        kittens.unregister()
    assert registry.tools() == [], "unregister must forget the tools"
    assert not hasattr(bpy.types, FRAME_CLASS), "unregister must remove the operator"


def test_frame_selected_finds_a_view_or_reports_that_there_is_none():
    frame = importlib.import_module("kittens.tools.frame_selected")
    assert frame.find_view(types.SimpleNamespace(area=None, window=None, screen=None)) == (None, None)
    area, region = frame.find_view(bpy.context)
    assert area is not None and area.type == frame.VIEW_3D, area
    assert region is not None and region.type == frame.WINDOW, region


def test_copied_tool_shows_up_after_a_reload():
    kittens = helpers.kittens()
    folder = _temp_tools()
    copied_file = folder / "kit14_copied_tool.py"
    module_name = f"{registry.TOOLS_PACKAGE}.kit14_copied_tool"
    kittens.register()
    try:
        with _tools_dir(folder):
            assert all(tool.name != "Copied test tool" for tool in registry.tools()), "the file was not there yet"
            copied_file.write_text(
                _tool_source("KITTENS_OT_kit14_copied", "kittens.kit14_copied", "Copied test tool"), encoding="utf-8"
            )
            # What the user does after dropping a file into tools/: Blender reloads Kittens (unregister + register).
            kittens.unregister()
            kittens.register()
            copied = [tool for tool in registry.tools() if tool.name == "Copied test tool"]
            assert len(copied) == 1, [tool.name for tool in registry.tools()]
            assert copied[0].section == "Tests", copied[0].section
            assert registry.sections().get("Tests") == copied, registry.sections()
            assert hasattr(bpy.types, "KITTENS_OT_kit14_copied"), "the copied tool's operator is not registered"
            bpy.ops.mesh.primitive_cube_add()
            assert bpy.ops.kittens.kit14_copied() == {"FINISHED"}
            bpy.ops.object.select_all(action="DESELECT")
    finally:
        kittens.unregister()
        _forget([module_name])


def test_broken_files_are_skipped_with_clear_messages():
    folder = helpers.temp_dir() / "broken_tools"
    sources = {
        "good_tool.py": _tool_source("KITTENS_OT_kit14_good", "kittens.kit14_good", "Good tool"),
        "syntax_error.py": "def broken(:\n    pass\n",
        "no_tool.py": "VALUE = 1\n",
        "missing_key.py": 'TOOL = {"name": "N", "section": "S", "operator": object}\n',
        "wrong_operator.py": 'TOOL = {"name": "N", "section": "S", "operator": "text", "how_to": "x"}\n',
        "non_string_idname.py": '''import bpy

class KITTENS_OT_kit14_bad_idname(bpy.types.Operator):
    bl_idname = 42
    bl_label = "Bad idname"

    def execute(self, context):
        return {"FINISHED"}

TOOL = {"name": "Bad idname", "section": "S", "operator": KITTENS_OT_kit14_bad_idname, "how_to": "x"}
''',
        "raising_tool.py": 'def __getattr__(name):\n    raise RuntimeError("boom")\n',
        "__init__.py": "def broken(:\n",
        "notes.txt": "not a tool\n",
    }
    module_names = []
    try:
        for file_name, source in sources.items():
            _, module_name = _write(folder, file_name, source)
            module_names.append(module_name)
        found, problems = registry.discover(folder)
        assert [tool.name for tool in found] == ["Good tool"], [tool.name for tool in found]
        broken = (
            "syntax_error.py",
            "no_tool.py",
            "missing_key.py",
            "wrong_operator.py",
            "non_string_idname.py",
            "raising_tool.py",
        )
        assert len(problems) == len(broken), problems
        message = "\n".join(problems)
        for file_name in broken:
            assert file_name in message, f"{file_name} is not named in: {problems}"
        assert "cannot import" in message and "SyntaxError" in message, problems
        assert "no TOOL dict" in message, problems
        assert "missing" in message and "how_to" in message, problems
        assert "bpy.types.Operator subclass" in message, problems
        assert "needs a bl_idname" in message, problems
        assert "unexpected error" in message and "RuntimeError" in message, problems
    finally:
        _forget(module_names)


def test_a_tool_that_cannot_register_is_skipped_with_a_message():
    bad_label = '''import bpy

class KITTENS_OT_kit14_bad_label(bpy.types.Operator):
    bl_idname = "kittens.kit14_bad_label"
    bl_label = 5

    def execute(self, context):
        return {"FINISHED"}

TOOL = {"name": "Bad label", "section": "Tests", "operator": KITTENS_OT_kit14_bad_label, "how_to": "x"}
'''
    folder = _temp_tools(
        [
            ("kit14_syntax_error.py", "def broken(:\n    pass\n"),
            ("kit14_bad_options.py", _tool_source("KITTENS_OT_kit14_bad", "kittens.kit14_bad", "Bad", options="BOGUS")),
            ("kit14_bad_label.py", bad_label),
        ]
    )
    module_names = [
        f"{registry.TOOLS_PACKAGE}.kit14_syntax_error",
        f"{registry.TOOLS_PACKAGE}.kit14_bad_options",
        f"{registry.TOOLS_PACKAGE}.kit14_bad_label",
    ]
    kittens = helpers.kittens()
    output = io.StringIO()
    try:
        with _tools_dir(folder):
            with contextlib.redirect_stdout(output):
                kittens.register()
            message = output.getvalue()
            assert "Kittens: skipped tool file kit14_syntax_error.py" in message, message
            assert "Kittens: skipped tool file kit14_bad_options.py" in message, message
            assert "Kittens: skipped tool file kit14_bad_label.py" in message, message
            assert "BOGUS" in message, message
            assert "bl_label" in message, message
            assert any(tool.name == "Frame selected" for tool in registry.tools()), registry.tools()
            assert hasattr(bpy.types, FRAME_CLASS), "the good tool must still be registered"
    finally:
        kittens.unregister()
        _forget(module_names)


def test_a_tool_can_draw_its_own_controls_and_keep_a_property():
    """KIT-32: a tool brings its fields (TOOL['draw']) and its own properties (register/unregister)."""
    source = _tool_source("KITTENS_OT_kit32_controls", "kittens.kit32_controls", "Own controls")
    source += '''

def draw(layout):
    layout.label(text="The tool's own list")


def register():
    bpy.types.Scene.kit32_tool_value = bpy.props.StringProperty(name="Value")


def unregister():
    if hasattr(bpy.types.Scene, "kit32_tool_value"):
        del bpy.types.Scene.kit32_tool_value


TOOL["draw"] = draw
'''
    folder = helpers.temp_dir() / "own_controls"
    _path, module_name = _write(folder, "kit32_controls.py", source)
    kittens = helpers.kittens()

    class Layout:
        """Records the labels a tool draws."""

        def __init__(self, record):
            self.record = record
            self.scale_y = 1.0

        def label(self, text="", **options):
            self.record.append(text)

        def box(self):
            return self

        def column(self, align=False):
            return self

        def operator(self, idname, text="", **options):
            return None

    try:
        with _tools_dir(folder):
            kittens.register()
            tool = next(item for item in registry.tools() if item.name == "Own controls")
            assert tool.draw is not None, "TOOL['draw'] was not kept"
            assert hasattr(bpy.types.Scene, "kit32_tool_value"), "the tool's register() did not run"
            labels = []
            panel = importlib.import_module("kittens.ui.panel")
            panel.draw_sections(Layout(labels), {"Tests": [tool]})
            assert "The tool's own list" in labels, labels
    finally:
        kittens.unregister()
        _forget([module_name])
        assert not hasattr(bpy.types.Scene, "kit32_tool_value"), "the tool's unregister() did not run"


def test_a_tool_with_a_bad_draw_or_a_failing_setup_is_skipped():
    bad_draw = _tool_source("KITTENS_OT_kit32_bad_draw", "kittens.kit32_bad_draw", "Bad draw")
    bad_draw += '\nTOOL["draw"] = "text"\n'
    bad_setup = _tool_source("KITTENS_OT_kit32_bad_setup", "kittens.kit32_bad_setup", "Bad setup")
    bad_setup += '\n\ndef register():\n    raise RuntimeError("no property")\n'
    folder = helpers.temp_dir() / "bad_draw"
    paths = [
        _write(folder, "kit32_bad_draw.py", bad_draw),
        _write(folder, "kit32_bad_setup.py", bad_setup),
    ]
    module_names = [module_name for _path, module_name in paths]
    kittens = helpers.kittens()
    registered = False
    try:
        found, problems = registry.discover(folder)
        assert [tool.name for tool in found] == ["Bad setup"], [tool.name for tool in found]
        message = "\n".join(problems)
        assert "TOOL['draw'] must be a function" in message, problems
        output = io.StringIO()
        with _tools_dir(folder), contextlib.redirect_stdout(output):
            registered = True
            kittens.register()
        assert "kit32_bad_setup.py" in output.getvalue(), output.getvalue()
        assert "no property" in output.getvalue(), output.getvalue()
        assert not hasattr(bpy.types, "KITTENS_OT_kit32_bad_setup"), "a failed setup must not register the operator"
    finally:
        if registered:
            try:
                kittens.unregister()
            except (RuntimeError, ValueError):
                pass  # a partially registered add-on may have lost a class already
        _forget(module_names)


def test_discover_sorts_by_section_then_name():
    folder = helpers.temp_dir() / "sorted_tools"
    files = [
        ("z_tool.py", _tool_source("KITTENS_OT_kit14_z", "kittens.kit14_z", "Zebra", "Zeta")),
        ("b_tool.py", _tool_source("KITTENS_OT_kit14_b", "kittens.kit14_b", "Beta", "Alpha")),
        ("a_tool.py", _tool_source("KITTENS_OT_kit14_a", "kittens.kit14_a", "Apple", "Alpha")),
    ]
    module_names = []
    try:
        for file_name, source in files:
            _, module_name = _write(folder, file_name, source)
            module_names.append(module_name)
        found, problems = registry.discover(folder)
        assert problems == [], problems
        assert [tool.name for tool in found] == ["Apple", "Beta", "Zebra"], [tool.name for tool in found]
        assert [tool.section for tool in found] == ["Alpha", "Alpha", "Zeta"]
    finally:
        _forget(module_names)


def test_second_tool_with_the_same_operator_idname_is_skipped():
    folder = helpers.temp_dir() / "duplicate_tools"
    first = _tool_source("KITTENS_OT_kit14_first", "kittens.kit14_shared", "First")
    second = _tool_source("KITTENS_OT_kit14_second", "kittens.kit14_shared", "Second")
    paths = [_write(folder, "a_first.py", first), _write(folder, "b_second.py", second)]
    try:
        found, problems = registry.discover(folder)
        assert [tool.name for tool in found] == ["First"], [tool.name for tool in found]
        assert len(problems) == 1, problems
        assert "b_second.py" in problems[0] and "a_first.py" in problems[0], problems
    finally:
        _forget([module_name for _, module_name in paths])


def test_tools_may_share_a_python_class_name():
    """Blender tells operators apart by ``bl_idname``: the same class name in two files is no clash."""
    folder = _temp_tools(
        [
            ("kit14_shared_one.py", _tool_source("KITTENS_OT_kit14_shared", "kittens.kit14_one", "First")),
            ("kit14_shared_two.py", _tool_source("KITTENS_OT_kit14_shared", "kittens.kit14_two", "Second")),
        ]
    )
    module_names = [f"{registry.TOOLS_PACKAGE}.kit14_shared_one", f"{registry.TOOLS_PACKAGE}.kit14_shared_two"]
    kittens = helpers.kittens()
    try:
        with _tools_dir(folder):
            kittens.register()
            names = [tool.name for tool in registry.tools()]
            assert "First" in names and "Second" in names, names
            bpy.ops.mesh.primitive_cube_add()
            assert bpy.ops.kittens.kit14_one() == {"FINISHED"}
            assert bpy.ops.kittens.kit14_two() == {"FINISHED"}
            bpy.ops.object.select_all(action="DESELECT")
    finally:
        kittens.unregister()
        _forget(module_names)


if __name__ == "__main__":
    helpers.run(globals())
