# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool registry (KIT-14): tools are plug-ins – one file each, found automatically.

Every ``kittens/tools/*.py`` (except ``__init__.py``) is a tool. It defines an operator and a module-level ``TOOL``
dict::

    TOOL = {
        "name": "Frame selected",                  # button text
        "section": "View",                         # panel section the button goes into
        "operator": KITTENS_OT_frame_selected,     # a bpy.types.Operator subclass defined in the same file
        "how_to": "Click a part, then this button: the view zooms to it.",  # short help under the button
        "draw": draw_my_controls,                  # optional: the tool's own controls above its button
    }

:func:`discover` imports every tool file and checks its ``TOOL``; :func:`register` registers the operators and keeps
the tools, so the panel (``ui/panel.py``) draws one box per ``section`` with a big button and the how-to text below
it. Adding a tool needs no change anywhere else: drop the file into ``tools/`` and reload Kittens.

A tool that needs more than a button gives ``TOOL`` a ``draw(layout)`` function; the panel calls it above the
button, and the tool draws its own fields there (``tools/fit_pick.py`` lists the guns this way). A tool that keeps
properties may also define module-level ``register()`` and ``unregister()``: :func:`register` calls them once per
tool, before its operator is registered, and :func:`unregister` calls them again after the operator is removed.

A broken file – bad Python, no ``TOOL``, missing or empty keys, a ``draw`` that is not callable, an operator that
is not a ``bpy.types.Operator`` subclass, or an operator another tool already uses – is skipped with a message that
names the file. A tool whose own ``register()`` fails is skipped the same way. It never stops Kittens or the other
tools from loading.

:func:`unregister` removes exactly the operators :func:`register` registered, so the add-on can be disabled and
enabled again (Blender's "Reload Scripts") any number of times.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import bpy

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"

# The add-on's package, e.g. "kittens" (from source) or "bl_ext.user_default.kittens" (installed).
ADDON_PACKAGE = __package__.rpartition(".")[0] if __package__ and "." in __package__ else (__package__ or "kittens")
TOOLS_PACKAGE = f"{ADDON_PACKAGE}.tools"
REQUIRED_KEYS = ("name", "section", "operator", "how_to")
SKIPPED_FILE = "__init__.py"


class ToolError(Exception):
    """A tool file cannot be used; the message says what is wrong with it."""


@dataclass
class Tool:
    """One registered tool, built from a tool file's ``TOOL``."""

    name: str
    section: str
    operator: type  # bpy.types.Operator subclass
    how_to: str
    module: str  # the tool file's name without .py, e.g. "frame_selected" (used in skip messages)
    draw: object | None = None  # optional draw(layout): the tool's own controls, above its button
    plugin: object | None = None  # the tool's module, for its optional register() / unregister()


_tools: list[Tool] = []


def discover(tools_dir: str | os.PathLike | None = None) -> tuple[list[Tool], list[str]]:
    """Import every tool file in ``tools_dir`` (default :data:`TOOLS_DIR`) and read its ``TOOL``.

    Returns ``(tools, problems)``: the valid tools sorted by section and name, and one message per skipped file
    (import error, no ``TOOL``, missing key, wrong operator, duplicate operator name). Does not register anything.
    """
    base = Path(tools_dir) if tools_dir is not None else TOOLS_DIR
    tools: list[Tool] = []
    problems: list[str] = []
    owners: dict[str, str] = {}
    for path in _tool_files(base):
        try:
            tool = _read(_import(path), path.stem)
        except ToolError as error:
            problems.append(f"{path.name}: {error}")
            continue
        except Exception as error:  # noqa: BLE001 – a tool's own code must never stop the others
            problems.append(f"{path.name}: unexpected error: {type(error).__name__}: {error}")
            continue
        owner = owners.get(tool.operator.bl_idname)
        if owner is not None:
            problems.append(f"{path.name}: operator '{tool.operator.bl_idname}' is already used by {owner}")
            continue
        owners[tool.operator.bl_idname] = path.name
        tools.append(tool)
    tools.sort(key=lambda tool: (tool.section.casefold(), tool.name.casefold(), tool.module))
    return tools, problems


def tools() -> list[Tool]:
    """Return the tools registered by :func:`register` (empty before)."""
    return list(_tools)


def sections() -> dict[str, list[Tool]]:
    """Return the registered tools grouped by panel section, sections in display order (alphabetical)."""
    grouped: dict[str, list[Tool]] = {}
    for tool in _tools:
        grouped.setdefault(tool.section, []).append(tool)
    return grouped


def register():
    """Discover the tools, register their operators, report skipped files in the console.

    Safe to call again (Blender's reload): the operators registered by the previous call are removed first.
    """
    unregister()
    found, problems = discover()
    for problem in problems:
        print(f"Kittens: skipped tool file {problem}")
    for tool in found:
        setup = getattr(tool.plugin, "register", None)
        if callable(setup):
            try:
                setup()
            except Exception as error:  # noqa: BLE001 – one broken tool must not stop the others
                print(f"Kittens: skipped tool file {tool.module}.py: its register() failed: {error}")
                continue
        try:
            bpy.utils.register_class(tool.operator)
        except Exception as error:  # noqa: BLE001 – one broken tool must not stop the others
            _teardown(tool)
            print(f"Kittens: skipped tool file {tool.module}.py: cannot register '{tool.operator.bl_idname}': {error}")
            continue
        _tools.append(tool)


def unregister():
    """Unregister every operator :func:`register` registered and forget the tools."""
    for tool in reversed(_tools):
        try:
            bpy.utils.unregister_class(tool.operator)
        except (RuntimeError, ValueError):
            pass  # already gone (Blender replaced it during a reload); nothing to remove
        _teardown(tool)
    _tools.clear()


def _teardown(tool: Tool) -> None:
    """Call the tool's own ``unregister()``, if it has one; a failure is reported, never raised."""
    teardown = getattr(tool.plugin, "unregister", None)
    if callable(teardown):
        try:
            teardown()
        except Exception as error:  # noqa: BLE001 – a tool cannot stop the add-on from shutting down
            print(f"Kittens: cannot clean up tool file {tool.module}.py: {error}")


def _tool_files(base: Path) -> list[Path]:
    """The tool files in ``base``: ``*.py`` except ``__init__.py``, in a stable order."""
    if not base.is_dir():
        return []
    return sorted(
        (path for path in base.iterdir() if path.is_file() and path.suffix == ".py" and path.name != SKIPPED_FILE),
        key=lambda path: path.name.casefold(),
    )


def _import(path: Path):
    """Execute one tool file as a module of the add-on's ``tools`` package and return the module."""
    module_name = f"{TOOLS_PACKAGE}.{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ToolError("not a Python file")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as error:  # noqa: BLE001 – a broken tool must not stop the others
        sys.modules.pop(module_name, None)
        raise ToolError(f"cannot import: {type(error).__name__}: {error}") from error
    return module


def _read(module, stem: str) -> Tool:
    """Check a tool module's ``TOOL`` dict and turn it into a :class:`Tool`; ``stem`` is its file's name."""
    description = getattr(module, "TOOL", None)
    if description is None:
        raise ToolError("no TOOL dict")
    if not isinstance(description, dict):
        raise ToolError(f"TOOL must be a dict, not {type(description).__name__}")
    missing = [key for key in REQUIRED_KEYS if key not in description]
    if missing:
        raise ToolError("TOOL is missing " + ", ".join(f"'{key}'" for key in missing))
    for key in ("name", "section", "how_to"):
        value = description[key]
        if not isinstance(value, str) or not value.strip():
            raise ToolError(f"TOOL['{key}'] must be non-empty text")
    operator = description["operator"]
    if not isinstance(operator, type) or not issubclass(operator, bpy.types.Operator):
        raise ToolError("TOOL['operator'] must be a bpy.types.Operator subclass")
    bl_idname = getattr(operator, "bl_idname", "")
    if not isinstance(bl_idname, str) or "." not in bl_idname:
        raise ToolError(f"operator {operator.__name__} needs a bl_idname like 'kittens.example'")
    draw = description.get("draw")
    if draw is not None and not callable(draw):
        raise ToolError("TOOL['draw'] must be a function")
    return Tool(
        name=description["name"].strip(),
        section=description["section"].strip(),
        operator=operator,
        how_to=description["how_to"].strip(),
        module=stem,
        draw=draw,
        plugin=module,
    )
