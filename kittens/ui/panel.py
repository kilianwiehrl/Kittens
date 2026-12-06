# SPDX-License-Identifier: GPL-2.0-or-later
"""The Kittens side panel – STUB, filled in by KIT-13.

One panel in the 3D view's sidebar (tab "Kittens") with big buttons: open and save on top, then one section per tool
section the registry reports (``core/registry.py`` → ``sections()``), each tool as a button with its short how-to
text underneath.
"""

from __future__ import annotations

PANEL_CATEGORY = "Kittens"  # sidebar tab name


def draw_sections(layout, sections: dict) -> None:
    """Draw one box per section in ``sections`` (name -> list of ``registry.Tool``) into ``layout``.

    Each tool is a big button for its operator with its how-to text below. Filled in by KIT-13.
    """
    raise NotImplementedError("panel.draw_sections – KIT-13")


def register():
    """Register the side panel class(es). Filled in by KIT-13."""


def unregister():
    """Unregister what :func:`register` registered. Filled in by KIT-13."""
