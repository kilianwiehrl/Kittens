# SPDX-License-Identifier: GPL-2.0-or-later
"""Project profiles: list and load a game's ``profile.json`` (KIT-12).

A profile is a folder ``kittens/profiles/<id>/`` with a ``profile.json`` and optional Python hook scripts. It says
everything game-specific: where the models, their editable sources and icons are, units and axes, marker names, which
models are protected, and which scripts do fitting or rigging. The core never hard-codes one game.

A game project can ship its own profile at ``<game_project>/kittens/profile.json`` (KIT-64). :func:`load_active` uses
it first and falls back to the built-in ``kittens/profiles/<id>/profile.json`` named by the settings. Its ``format``
says which Kittens the profile needs – a number this Kittens does not know is refused with "this profile needs a
newer Kittens", and a missing field counts as 1. Hook scripts of a game's own profile are dropped until the user
allows that game in the add-on preferences (off by default), so code from a game repository never runs silently.

Paths in a profile are relative to the game project from the local settings (``Settings.game_project``); a profile
never holds a machine path – :func:`load` refuses one. The keys and what they mean are written down in ``MODELER.md``
("Profile file"); the St. Operators profile follows the contract in ``MODELER.md``. Unknown keys are kept in
:attr:`Profile.extra` so a newer profile still loads.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"
PROFILE_FILE = "profile.json"
GAME_PROFILE = Path("kittens") / PROFILE_FILE  # a game project's own profile, relative to its root
GAME_PROFILE_ID = "game"  # the id a game's own profile is loaded with
FORMAT = 1  # the profile format this Kittens reads; a higher number needs a newer Kittens
AXES = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")


class ProfileError(Exception):
    """A profile is missing or broken; the message names the profile and what is wrong."""


@dataclass
class Profile:
    """A loaded project profile. Later issues may add fields; existing ones keep their meaning."""

    id: str
    name: str
    root: Path  # base for relative hook scripts: the profile folder, or the game project for a game profile
    model_folders: list[str] = field(default_factory=list)  # globs relative to the game project, e.g. "game/modules/*/models/*"
    source_rules: list[dict] = field(default_factory=list)  # how to find a model's editable .blend source
    base_rules: list[dict] = field(default_factory=list)  # how a clip finds the base model it is checked against
    icon_folder: str = ""  # pattern for preview icons, relative to the game project
    units: str = "METERS"
    up_axis: str = "+Y"  # axis "up" in the exported .glb
    forward_axis: str = "+X"  # where a gun's muzzle points in Blender
    markers: dict[str, str] = field(default_factory=dict)  # role -> empty name, e.g. {"muzzle": "Muzzle"}
    protected_list: str = ""  # file (relative to the game project) listing hand-edited models never to overwrite
    hooks: dict[str, str] = field(default_factory=dict)  # hook name -> script path (game project or profile folder)
    extra: dict = field(default_factory=dict)  # keys this version does not know yet
    format: int = FORMAT  # profile format version; a higher one needs a newer Kittens
    source: Path | None = None  # the profile.json this profile came from
    from_game: bool = False  # True when <game_project>/kittens/profile.json was used
    hooks_skipped: bool = False  # the game's hooks were not allowed and were dropped

    @property
    def origin(self) -> str:
        """Where the profile came from, for the panel and the check: "from the game project" or "built-in"."""
        return "from the game project" if self.from_game else "built-in"


def list_ids(profiles_dir: str | os.PathLike | None = None) -> list[str]:
    """Return the ids of all profiles (folder names with a ``profile.json``) in ``profiles_dir``, sorted.

    ``profiles_dir`` defaults to :data:`PROFILES_DIR`. A missing folder is not an error – the result is empty.
    Folders starting with ``.`` or ``_`` are skipped (scratch folders and editor leftovers).
    """
    base = Path(profiles_dir) if profiles_dir is not None else PROFILES_DIR
    if not base.is_dir():
        return []
    return sorted(
        folder.name
        for folder in base.iterdir()
        if folder.is_dir() and not folder.name.startswith((".", "_")) and (folder / PROFILE_FILE).is_file()
    )


def load(profile_id: str, profiles_dir: str | os.PathLike | None = None) -> Profile:
    """Load the profile ``profile_id`` and return a :class:`Profile`.

    Reads ``<profiles_dir>/<profile_id>/profile.json`` (``profiles_dir`` defaults to :data:`PROFILES_DIR`), checks
    it and fills every field. A missing profile, bad JSON, a missing required key or a wrong type raises
    :class:`ProfileError` with a clear message. The file is UTF-8 with or without a byte-order mark (KIT-57).
    """
    _check_id(profile_id)
    base = Path(profiles_dir) if profiles_dir is not None else PROFILES_DIR
    root = base / profile_id
    file = root / PROFILE_FILE
    if not file.is_file():
        known = list_ids(base)
        hint = f" Known profiles: {', '.join(known)}." if known else ""
        raise ProfileError(f"Profile '{profile_id}' not found: {file} has no {PROFILE_FILE}.{hint}")
    return _from_file(file, profile_id, root, from_game=False)


def load_game(game_project: str | os.PathLike) -> Profile | None:
    """Load the profile a game project ships at ``<game_project>/kittens/profile.json``, or return None.

    The file has the same format as a built-in profile. Its root is the game project, so relative hook scripts
    point into the game (e.g. ``tools/models/fit_gear.py``). A broken file raises :class:`ProfileError` that names it.
    """
    file = Path(game_project) / GAME_PROFILE
    if not file.is_file():
        return None
    try:
        return _from_file(file, GAME_PROFILE_ID, Path(game_project), from_game=True)
    except ProfileError as error:
        raise ProfileError(f"Game profile {file}: {error}") from error


def load_active(
    settings=None, *, hooks_allowed: bool | None = None, required: bool = True
) -> Profile | None:
    """Return the active profile: the game project's own profile first, else the built-in one.

    ``settings`` defaults to the local settings; the game project in them decides whether
    ``<game_project>/kittens/profile.json`` exists and wins. Without one the built-in profile named by
    ``settings.profile`` is loaded with :func:`load`. ``hooks_allowed`` says whether the game's hook scripts may
    run; None reads the add-on preference (:func:`game_hooks_allowed`, off by default). A game profile whose hooks
    are not allowed loads them as ``{}`` and sets :attr:`Profile.hooks_skipped`, so the panel can say so.
    ``required=False`` returns None instead of raising when neither profile exists; opening and saving then work
    with the plain defaults.
    """
    from . import settings as settings_module

    settings = settings if settings is not None else settings_module.load()
    game = settings.game_project_path
    if game is not None:
        profile = load_game(game)
        if profile is not None:
            allowed = hooks_allowed if hooks_allowed is not None else game_hooks_allowed(game)
            if profile.hooks and not allowed:
                profile.hooks = {}
                profile.hooks_skipped = True
            return profile
    if not settings.profile:
        if not required:
            return None
        where = f"{game / GAME_PROFILE} does not exist and " if game is not None else ""
        raise ProfileError(
            f"No profile: {where}the settings name none. Set \"profile\" in modeler.local.json."
        )
    return load(settings.profile)


def game_hooks_allowed(game_project: str | os.PathLike, preferences=None) -> bool:
    """Whether the user allowed this game project's hook scripts in the add-on preferences.

    The preference holds the one game project the user allowed; it is empty by default, so no game's hooks run.
    ``preferences`` defaults to the add-on's; without the add-on (scripts, tests) no game's hooks are allowed.
    """
    if preferences is None:
        preferences = _addon_preferences()
    if preferences is None:
        return False
    allowed = getattr(preferences, "game_hooks_game", "")
    if not allowed:
        return False
    return os.path.normcase(str(Path(allowed))) == os.path.normcase(str(Path(game_project)))


def _addon_preferences():
    """The Kittens add-on preferences, or None outside Blender or while the add-on is not enabled."""
    try:
        import bpy
    except ImportError:
        return None
    from . import settings as settings_module

    addon = bpy.context.preferences.addons.get(settings_module.ADDON_PACKAGE)
    return getattr(addon, "preferences", None) if addon is not None else None


def _from_file(file: Path, profile_id: str, root: Path, *, from_game: bool) -> Profile:
    """Read, check and fill one ``profile.json`` (``load`` and ``load_game`` both come here)."""
    try:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise ProfileError(f"Profile '{profile_id}': cannot read {file}: {error}") from error
    if not isinstance(data, dict):
        raise ProfileError(f"Profile '{profile_id}': {PROFILE_FILE} must hold a JSON object")

    format_version = _format_version(data, profile_id)
    model_folders = _required_texts(data, "model_folders", profile_id)
    source_rules = _source_rules(data, profile_id)
    base_rules = _base_rules(data, profile_id)
    icon_folder = _optional_text(data, "icon_folder", profile_id)
    protected_list = _optional_text(data, "protected_list", profile_id)
    hooks = _text_map(data, "hooks", profile_id)
    for folder in model_folders:
        _check_relative(folder, "model_folders", profile_id)
    _check_relative(icon_folder, "icon_folder", profile_id)
    _check_relative(protected_list, "protected_list", profile_id)
    for rule in source_rules:
        _check_relative(rule["folder"], "source_rules.folder", profile_id)
    for name, script in hooks.items():
        _check_relative(script, f"hooks.{name}", profile_id)

    return Profile(
        id=profile_id,
        name=_required_text(data, "name", profile_id),
        root=root,
        model_folders=model_folders,
        source_rules=source_rules,
        base_rules=base_rules,
        icon_folder=icon_folder,
        units=_optional_text(data, "units", profile_id, "METERS"),
        up_axis=_optional_text(data, "up_axis", profile_id, "+Y", AXES),
        forward_axis=_optional_text(data, "forward_axis", profile_id, "+X", AXES),
        markers=_text_map(data, "markers", profile_id),
        protected_list=protected_list,
        hooks=hooks,
        extra=data,  # every key the helpers above did not take
        format=format_version,
        source=file,
        from_game=from_game,
    )


def _format_version(data: dict, profile_id: str) -> int:
    """Return the profile's ``format``; missing counts as 1, a number above :data:`FORMAT` is refused."""
    if "format" not in data:
        return FORMAT
    value = data.pop("format")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ProfileError(f"Profile '{profile_id}': 'format' must be a whole number of 1 or more, not {value!r}")
    if value > FORMAT:
        raise ProfileError(
            f"Profile '{profile_id}' is format {value}: this profile needs a newer Kittens "
            f"(this one reads format {FORMAT})."
        )
    return value


def _check_id(profile_id: str) -> None:
    if not isinstance(profile_id, str) or not profile_id.strip():
        raise ProfileError(f"Profile id must be non-empty text, not {profile_id!r}")
    if profile_id in (".", "..") or any(character in profile_id for character in ("/", "\\", ":")):
        raise ProfileError(f"Profile id '{profile_id}' must be a plain folder name")


def _check_relative(text: str, key: str, profile_id: str) -> None:
    # "/x" is not "absolute" to pathlib on Windows, so check both separators explicitly.
    if text and (":" in text or text.startswith(("/", "\\")) or Path(text).is_absolute()):
        raise ProfileError(f"Profile '{profile_id}': '{key}' must be relative to the game project, not '{text}'")


def _text(value, key: str, profile_id: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProfileError(f"Profile '{profile_id}': '{key}' must be non-empty text")
    return value.strip()


def _required_text(data: dict, key: str, profile_id: str) -> str:
    if key not in data:
        raise ProfileError(f"Profile '{profile_id}': '{key}' is missing in {PROFILE_FILE}")
    return _text(data.pop(key), key, profile_id)


def _optional_text(data: dict, key: str, profile_id: str, default: str = "", allowed=None) -> str:
    if key not in data:
        return default
    text = _text(data.pop(key), key, profile_id)
    if allowed is not None and text not in allowed:
        raise ProfileError(
            f"Profile '{profile_id}': '{key}' must be one of {', '.join(allowed)}, not '{text}'"
        )
    return text


def _required_texts(data: dict, key: str, profile_id: str) -> list[str]:
    if key not in data:
        raise ProfileError(f"Profile '{profile_id}': '{key}' is missing in {PROFILE_FILE}")
    value = data.pop(key)
    if not isinstance(value, list) or not value:
        raise ProfileError(f"Profile '{profile_id}': '{key}' must be a list with at least one text")
    return [_text(item, key, profile_id) for item in value]


def _text_map(data: dict, key: str, profile_id: str) -> dict[str, str]:
    if key not in data:
        return {}
    value = data.pop(key)
    if not isinstance(value, dict):
        raise ProfileError(f"Profile '{profile_id}': '{key}' must be an object of name -> text")
    return {name: _text(target, f"{key}.{name}", profile_id) for name, target in value.items()}


def _text_list(rule: dict, key: str, entry: str, profile_id: str) -> list[str]:
    """An optional list of non-empty texts in a rule, such as the ``kinds`` it applies to."""
    value = rule.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise ProfileError(f"Profile '{profile_id}': {entry}: '{key}' must be a list of texts")
    return [item.strip() for item in value]


def _source_rules(data: dict, profile_id: str) -> list[dict]:
    if "source_rules" not in data:
        return []
    value = data.pop("source_rules")
    if not isinstance(value, list):
        raise ProfileError(f"Profile '{profile_id}': 'source_rules' must be a list of objects")
    rules = []
    for position, rule in enumerate(value, start=1):
        if not isinstance(rule, dict):
            raise ProfileError(f"Profile '{profile_id}': 'source_rules' entry {position} must be an object")
        if "folder" not in rule:
            raise ProfileError(
                f"Profile '{profile_id}': 'source_rules' entry {position} needs 'folder', "
                'e.g. "tools/models/blend/{name}.blend"'
            )
        rules.append(
            {
                **rule,
                "folder": _text(rule["folder"], "source_rules.folder", profile_id),
                "kinds": _text_list(rule, "kinds", f"'source_rules' entry {position}", profile_id),
            }
        )
    return rules


def _base_rules(data: dict, profile_id: str) -> list[dict]:
    """``base_rules``: how a model that has no source of its own finds the base model it is checked against."""
    if "base_rules" not in data:
        return []
    value = data.pop("base_rules")
    if not isinstance(value, list):
        raise ProfileError(f"Profile '{profile_id}': 'base_rules' must be a list of objects")
    rules = []
    for position, rule in enumerate(value, start=1):
        if not isinstance(rule, dict):
            raise ProfileError(f"Profile '{profile_id}': 'base_rules' entry {position} must be an object")
        if "suffixes" not in rule:
            raise ProfileError(
                f"Profile '{profile_id}': 'base_rules' entry {position} needs 'suffixes', "
                'e.g. ["_run", "_idle"]'
            )
        suffixes = rule.get("suffixes")
        if (
            not isinstance(suffixes, list)
            or not suffixes
            or not all(isinstance(suffix, str) and suffix.strip() for suffix in suffixes)
        ):
            raise ProfileError(
                f"Profile '{profile_id}': 'base_rules' entry {position}: 'suffixes' must be a list of texts"
            )
        rules.append(
            {
                **rule,
                "kinds": _text_list(rule, "kinds", f"'base_rules' entry {position}", profile_id),
                "suffixes": [suffix.strip() for suffix in suffixes],
            }
        )
    return rules


def register():
    pass


def unregister():
    pass
