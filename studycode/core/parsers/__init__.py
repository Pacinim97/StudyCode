"""Registro dei parser per linguaggio.

Per aggiungere un linguaggio (milestone M4): scrivere un modulo con una classe
che abbia `language` e `parse(text, path) -> FileIndex`, e registrarla qui.
"""
from __future__ import annotations

import importlib

# identificativo del linguaggio (come in workspace.LANGUAGES) -> "modulo:Classe"
_REGISTRY = {
    "python": "studycode.core.parsers.python:PythonParser",
    "javascript": "studycode.core.parsers.javascript:JavaScriptParser",
}
_cache: dict = {}


class ParserUnavailable(Exception):
    """tree-sitter o la grammatica del linguaggio non sono installati."""


def supported_languages() -> list[str]:
    return sorted(_REGISTRY)


def get_parser(language: str):
    """Restituisce il parser per il linguaggio, None se non è supportato."""
    if language not in _REGISTRY:
        return None
    if language not in _cache:
        module_name, cls_name = _REGISTRY[language].split(":")
        try:
            module = importlib.import_module(module_name)
            _cache[language] = getattr(module, cls_name)()
        except ImportError as exc:
            raise ParserUnavailable(f"{language}: {exc}") from exc
    return _cache[language]
