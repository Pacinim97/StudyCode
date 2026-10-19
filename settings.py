"""Impostazioni dell'utente, salvate in un piccolo file JSON nella cartella utente."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

DEFAULTS: dict = {
    "theme": "system",        # system | light | dark
    "lang": "it",             # it | en
    "tree_side": "right",     # right | left
    "tree_width": 300,
    "relations_height": 220,
    "show_tree": True,
    "show_relations": True,
    "font_size": 14,
    "last_folder": None,
}

_CHOICES = {
    "theme": {"system", "light", "dark"},
    "lang": {"it", "en"},
    "tree_side": {"right", "left"},
}
_RANGES = {
    "tree_width": (160, 900),
    "relations_height": (80, 900),
    "font_size": (10, 28),
}


def default_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "CodeMap" / "settings.json"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "codemap" / "settings.json"


def clean(data: dict) -> dict:
    """Tiene solo chiavi note con valori validi; il resto torna al valore predefinito."""
    out = dict(DEFAULTS)
    if not isinstance(data, dict):
        return out
    for key, value in data.items():
        if key not in DEFAULTS:
            continue
        if key in _CHOICES:
            if value in _CHOICES[key]:
                out[key] = value
        elif key in _RANGES:
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                lo, hi = _RANGES[key]
                out[key] = int(min(max(value, lo), hi))
        elif key in ("show_tree", "show_relations"):
            if isinstance(value, bool):
                out[key] = value
        elif key == "last_folder":
            if value is None or (isinstance(value, str) and len(value) < 4096):
                out[key] = value
    return out


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_path()
        self.data = self._load()

    def _load(self) -> dict:
        try:
            return clean(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return dict(DEFAULTS)

    def update(self, changes: dict) -> dict:
        merged = dict(self.data)
        if isinstance(changes, dict):
            merged.update(changes)
        self.data = clean(merged)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass  # le impostazioni non sono essenziali: l'app continua
        return self.data
