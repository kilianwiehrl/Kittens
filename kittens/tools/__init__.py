# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool plug-ins: one ``.py`` file per tool, each with a ``TOOL`` description.

The registry (``core/registry.py``, KIT-14) finds every file here and registers it – adding a tool needs no change
anywhere else. ``core/registry.py`` says what ``TOOL`` must contain.
"""
