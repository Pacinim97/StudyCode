"""Strumenti comuni ai parser tree-sitter."""
from __future__ import annotations

import re

_SPACES = re.compile(r"\s+")


class LineMap:
    """Converte le posizioni di tree-sitter (riga da 0, colonna in byte UTF-8)
    in posizioni dell'editor (riga da 1, colonna da 1 in unità UTF-16)."""

    def __init__(self, source: bytes) -> None:
        self._lines = source.split(b"\n")
        self._ascii: dict[int, bool] = {}

    def col(self, row: int, byte_col: int) -> int:
        if row >= len(self._lines):
            return byte_col + 1
        line = self._lines[row]
        is_ascii = self._ascii.get(row)
        if is_ascii is None:
            is_ascii = self._ascii[row] = line.isascii()
        if is_ascii:
            return byte_col + 1
        prefix = line[:byte_col].decode("utf-8", "replace")
        return len(prefix.encode("utf-16-le")) // 2 + 1

    def start(self, node) -> tuple[int, int]:
        r, c = node.start_point
        return r + 1, self.col(r, c)

    def end(self, node) -> tuple[int, int]:
        r, c = node.end_point
        return r + 1, self.col(r, c)

    @property
    def line_count(self) -> int:
        n = len(self._lines)
        return n - 1 if n and self._lines[-1] == b"" else n


def text_of(node, limit: int | None = None) -> str:
    s = node.text.decode("utf-8", "replace")
    if limit is not None and len(s) > limit:
        s = s[: limit - 1] + "…"
    return s


def one_line(s: str, limit: int = 300) -> str:
    s = _SPACES.sub(" ", s).strip()
    return s if len(s) <= limit else s[: limit - 1] + "…"


def count_errors(root) -> int:
    """Numero di nodi ERROR o mancanti (codice incompleto o con errori di sintassi)."""
    if not root.has_error:
        return 0
    count = 0
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "ERROR" or node.is_missing:
            count += 1
            continue
        if node.has_error:
            stack.extend(node.children)
    return count
