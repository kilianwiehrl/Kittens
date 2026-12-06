# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool registry – STUB, filled in by KIT-14.

Every ``kittens/tools/*.py`` (except ``__init__.py``) is a tool plug-in. It defines a module-level ``TOOL`` dict::

    TOOL = {
        "name": "Frame selected",           # button text
        "section": "View",                  # panel section the button goes into
        "operator": KITTENS_OT_frame_selected,  # a bpy.types.Operator subclass defined in the same file
        "how_to": "Select a part, click the button: the view zooms to it.",  # short help shown under the button
    }

The registry imports each file, registers its operator and lists it; the panel (``ui/panel.py``) draws one section
per ``section``. A broken tool file is skipped with a clear message – it never stops Kittens from loading.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"


@dataclass
class Tool:
    """One registered tool, built from a tool file's ``TOOL``."""

    name: str
    section: str
    operator: type  # bpy.types.Operator subclass
    how_to: str
    module: str  # module name of the tool file, e.g. "frame_selected"


def discover(tools_dir: str | os.PathLike | None = None) -> tuple[list[Tool], list[str]]:
    """Import every tool file in ``tools_dir`` (default :data:`TOOLS_DIR`) and read its ``TOOL``.

    Returns ``(tools, problems)``: the valid tools sorted by section and name, and one message per skipped file
    (import error, no ``TOOL``, missing key). Does not register anything. Filled in by KIT-14.
    """
    raise NotImplementedError("registry.discover – KIT-14")


def tools() -> list[Tool]:
    """Return the tools registered by :func:`register` (empty before). Filled in by KIT-14."""
    return []


def sections() -> dict[str, list[Tool]]:
    """Return the registered tools grouped by panel section, sections in display order. Filled in by KIT-14."""
    return {}


def register():
    """Discover the tools, register their operators, report skipped files in the console. Filled in by KIT-14."""


def unregister():
    """Unregister every operator :func:`register` registered and forget the tools. Filled in by KIT-14."""
