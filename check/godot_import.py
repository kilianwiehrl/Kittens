# SPDX-License-Identifier: GPL-2.0-or-later
"""Import the saved model copies in a temporary Godot project (KIT-21).

This is the KIT-19 stub. KIT-21 fills :func:`check` in: create a temp Godot project in ``work_dir``, copy every
:class:`compare.SavedModel.glb_path` into it, run the Godot console from ``settings.godot`` with
``--headless --path <project> --import`` and return one :class:`compare.CheckResult` per saved model, for example
``model`` = the model id, ``check`` = ``"godot.import"``, ``expected`` = ``"imports without errors"`` and
``found`` = Godot's message, passing when that copy imports. Until then the stub returns one clearly marked
skipped row with ``model="*"`` and ``check="godot.import (skipped)"``, so the report shows that the step ran
without claiming that it validated anything.

``run_check.py`` calls :func:`check` only for ``check.ps1 -Godot``, after the model checks. The saved copies live
in ``work_dir`` (the same temp folder); the game project is never written to.
"""

from __future__ import annotations

from compare import CheckResult


def check(models, settings, work_dir):
    """Return the Godot import rows for the saved copies (stub; KIT-21 fills this in).

    ``models`` is a list of ``compare.SavedModel``, ``settings`` the local settings (``settings.godot`` names the
    Godot console) and ``work_dir`` the check's temp folder.
    """
    print("Godot import check: not implemented yet (KIT-21); skipped.", flush=True)
    return [
        CheckResult(
            model="*",
            check="godot.import (skipped)",
            expected="the Godot import is skipped until KIT-21",
            found="skipped: not implemented yet (KIT-21)",
            passed=True,
        )
    ]
