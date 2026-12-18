"""Shared user settings with fast mtime-based live reload."""

from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("AYN_CONFIG", Path.home() / ".config" / "ayn"))
SETTINGS_PATH = CONFIG_DIR / "settings.json"

DEFAULTS: dict = {
    "icon_style": "metal_emerald",     # metal_emerald | metal | emerald | amber | light | dark
    "preedit_style": "teal_dark",      # teal_dark | amber_dark | mint_light | underline
    "preedit_mode": "latin",           # latin (Yamli-style) | arabic (live preview)
    "popup_theme": "dark",             # dark | light
    "popup_font_size": 13,             # pt for Noto Sans Arabic in IBus candidate menu
    "popup_orientation": "vertical",   # vertical | horizontal
    "show_osd": True,                  # brief floating pill when toggling mode
    "arabic_punctuation": False,       # , -> ،  ; -> ؛  ? -> ؟
    "smart_english_skip": True,        # auto-skip tech words, acronyms, camelCase, snake_case
}

# Preedit styling presets: (label, fg_rgb_or_None, bg_rgb_or_None, underline)
PREEDIT_STYLES: dict[str, tuple[str, int | None, int | None, bool]] = {
    "teal_dark": ("Teal pill (Dark editors)", 0xF0FDFA, 0x115E59, True),
    "amber_dark": ("Amber pill (Warm dark)", 0xFEF3C7, 0x92400E, True),
    "mint_light": ("Mint pill (Light editors)", 0x0F172A, 0xCCFBF1, True),
    "underline": ("Underline only", None, None, True),
}

ICON_STYLES: tuple[tuple[str, str], ...] = (
    ("metal_emerald", "Metal thorns — emerald (ع)"),
    ("metal", "Metal thorns — silver (ع)"),
    ("emerald", "Emerald badge (ع)"),
    ("amber", "Amber badge (ع)"),
    ("light", "Minimal light"),
    ("dark", "Minimal dark"),
)


def load_settings(path: Path = SETTINGS_PATH) -> dict:
    data = dict(DEFAULTS)
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except (ValueError, OSError):
            pass
    return data


def save_settings(settings: dict, path: Path = SETTINGS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")


class SettingsStore:
    """Live-reloading view of settings.json for hot loops like ibus_engine."""

    def __init__(self, path: Path = SETTINGS_PATH):
        self.path = path
        self._mtime: float | None = None
        self._data: dict = dict(DEFAULTS)
        self.reload()

    def reload(self) -> None:
        self._data = load_settings(self.path)
        try:
            self._mtime = self.path.stat().st_mtime if self.path.exists() else None
        except OSError:
            self._mtime = None

    def _maybe_reload(self) -> None:
        try:
            mtime = self.path.stat().st_mtime if self.path.exists() else None
        except OSError:
            mtime = None
        if mtime != self._mtime:
            self.reload()

    def get(self, key: str, default=None):
        self._maybe_reload()
        return self._data.get(key, DEFAULTS.get(key, default))

    def all(self) -> dict:
        self._maybe_reload()
        return dict(self._data)
