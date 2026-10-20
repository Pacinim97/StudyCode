"""Accesso in sola lettura (e scrittura controllata) alla cartella di progetto scelta.

Regola di sicurezza principale: nessun percorso può uscire dalla cartella radice,
né con "..", né con percorsi assoluti, né seguendo collegamenti simbolici.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

# Cartelle che non servono a studiare il codice e rallentano l'albero.
IGNORED_DIRS = frozenset({
    ".git", ".hg", ".svn",
    "node_modules", "__pycache__", ".venv", ".venv-build", "venv", "env",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
    ".idea", ".gradle", "target",
    ".studycode",   # dati di StudyCode (annotazioni): non è codice del progetto
})

META_DIR = ".studycode"
META_FILES = frozenset({"annotazioni.json"})   # gli unici file che StudyCode può creare
MAX_META_BYTES = 1024 * 1024

# Estensione -> identificativo del linguaggio in Monaco.
LANGUAGES = {
    ".py": "python", ".pyw": "python", ".pyi": "python",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell",
    ".rs": "rust",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript",
    ".java": "java",
    ".json": "json", ".md": "markdown", ".toml": "ini", ".ini": "ini", ".cfg": "ini",
    ".yaml": "yaml", ".yml": "yaml",
    ".html": "html", ".htm": "html", ".css": "css", ".xml": "xml",
    ".sql": "sql", ".bat": "bat", ".ps1": "powershell",
    ".txt": "plaintext",
}
SPECIAL_NAMES = {
    "Dockerfile": "dockerfile", "Makefile": "plaintext",
    ".gitignore": "plaintext", ".env.example": "plaintext",
}

MAX_FILE_BYTES = 2 * 1024 * 1024  # oltre i 2 MB non è codice da studiare


@dataclass
class WorkspaceError(Exception):
    code: str
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}" if self.detail else self.code


def decode_source(raw: bytes) -> tuple[str, str]:
    """Bytes -> (testo, codifica). UTF-8 se possibile, altrimenti latin-1 (mai un errore)."""
    try:
        text, encoding = raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        text, encoding = raw.decode("latin-1"), "latin-1"
    if text.startswith("﻿"):
        text, encoding = text[1:], "utf-8-sig"
    return text, encoding


def language_for(name: str) -> str:
    if name in SPECIAL_NAMES:
        return SPECIAL_NAMES[name]
    return LANGUAGES.get(Path(name).suffix.lower(), "plaintext")


class Workspace:
    def __init__(self, root: str | os.PathLike) -> None:
        try:
            resolved = Path(root).resolve(strict=True)
        except (FileNotFoundError, OSError) as exc:
            raise WorkspaceError("not_found", str(root)) from exc
        if not resolved.is_dir():
            raise WorkspaceError("not_a_folder", str(root))
        self.root = resolved

    @property
    def name(self) -> str:
        return self.root.name or str(self.root)

    # -- percorsi --------------------------------------------------------
    def _inside(self, p: Path) -> bool:
        return p == self.root or self.root in p.parents

    def resolve(self, rel: str) -> Path:
        """Trasforma un percorso relativo dell'interfaccia in un percorso reale sicuro."""
        rel = (rel or "").replace("\\", "/").strip("/")
        if rel and (Path(rel).is_absolute() or ":" in rel.split("/")[0]):
            raise WorkspaceError("outside_root", rel)
        candidate = (self.root / rel).resolve()
        if not self._inside(candidate):
            raise WorkspaceError("outside_root", rel)
        return candidate

    def relative(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    # -- elenco ----------------------------------------------------------
    def list_dir(self, rel: str = "") -> list[dict]:
        folder = self.resolve(rel)
        if not folder.is_dir():
            raise WorkspaceError("not_a_folder", rel)
        dirs, files = [], []
        try:
            entries = list(os.scandir(folder))
        except PermissionError as exc:
            raise WorkspaceError("permission_denied", rel) from exc
        for entry in entries:
            path = Path(entry.path)
            if entry.is_symlink():
                # Un collegamento è accettato solo se punta dentro la cartella.
                try:
                    target = path.resolve(strict=True)
                except OSError:
                    continue
                if not self._inside(target):
                    continue
            try:
                is_dir = entry.is_dir()
            except OSError:
                continue
            if is_dir:
                if entry.name in IGNORED_DIRS:
                    continue
                dirs.append({"name": entry.name, "path": self.relative(path), "type": "dir"})
            else:
                files.append({
                    "name": entry.name,
                    "path": self.relative(path),
                    "type": "file",
                    "language": language_for(entry.name),
                })
        key = lambda e: e["name"].lower()
        return sorted(dirs, key=key) + sorted(files, key=key)

    def iter_files(self, max_files: int = 20000):
        """Tutti i file del progetto (percorsi relativi), con le stesse regole dell'albero.

        Le cartelle già visitate vengono saltate, così un collegamento che punta
        a una cartella superiore non crea un giro infinito.
        """
        seen: set[Path] = set()
        stack = [self.root]
        count = 0
        while stack:
            folder = stack.pop()
            try:
                real = folder.resolve()
            except OSError:
                continue
            if real in seen or not self._inside(real):
                continue
            seen.add(real)
            try:
                entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
            except OSError:
                continue
            subdirs = []
            for entry in entries:
                path = Path(entry.path)
                if entry.is_symlink():
                    try:
                        if not self._inside(path.resolve(strict=True)):
                            continue
                    except OSError:
                        continue
                try:
                    if entry.is_dir():
                        if entry.name not in IGNORED_DIRS:
                            subdirs.append(path)
                        continue
                    if not entry.is_file():
                        continue
                except OSError:
                    continue
                yield path.relative_to(self.root).as_posix()
                count += 1
                if count >= max_files:
                    return
            stack.extend(reversed(subdirs))

    def read_source(self, rel: str) -> tuple[str, int, int] | None:
        """Testo di un file per l'indice: (testo, mtime_ns, size), o None se non è codice leggibile."""
        try:
            path = self.resolve(rel)
            stat = path.stat()
            if not path.is_file() or stat.st_size > MAX_FILE_BYTES:
                return None
            raw = path.read_bytes()
        except (OSError, WorkspaceError):
            return None
        if b"\x00" in raw[:8192]:
            return None
        return decode_source(raw)[0], stat.st_mtime_ns, stat.st_size

    def stat_key(self, rel: str) -> tuple[int, int] | None:
        try:
            st = self.resolve(rel).stat()
        except (OSError, WorkspaceError):
            return None
        return st.st_mtime_ns, st.st_size

    # -- lettura ---------------------------------------------------------
    def read_file(self, rel: str) -> dict:
        path = self.resolve(rel)
        if not path.is_file():
            raise WorkspaceError("not_a_file", rel)
        stat = path.stat()
        if stat.st_size > MAX_FILE_BYTES:
            raise WorkspaceError("too_large", f"{stat.st_size} byte")
        raw = path.read_bytes()
        if b"\x00" in raw[:8192]:
            raise WorkspaceError("binary", rel)
        text, encoding = decode_source(raw)
        return {
            "path": self.relative(path),
            "name": path.name,
            "content": text,
            "language": language_for(path.name),
            "encoding": encoding,
            "size": stat.st_size,
            "mtime_ns": str(stat.st_mtime_ns),  # stringa: in JS un intero così grande perde precisione
            "lines": text.count("\n") + (0 if text.endswith("\n") or not text else 1),
        }

    # -- dati di StudyCode (.studycode/) --------------------------------------
    def _meta_path(self, name: str) -> Path:
        if name not in META_FILES:
            raise WorkspaceError("bad_request", name)
        folder = self.root / META_DIR
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise WorkspaceError("outside_root", META_DIR)
        path = (folder / name)
        if path.is_symlink():
            raise WorkspaceError("outside_root", name)
        return path

    def read_meta(self, name: str) -> bytes | None:
        path = self._meta_path(name)
        try:
            if path.stat().st_size > MAX_META_BYTES:
                raise WorkspaceError("too_large", name)
            return path.read_bytes()
        except FileNotFoundError:
            return None

    def write_meta(self, name: str, data: bytes) -> None:
        """Scrive un file di StudyCode in .studycode/ (crea la cartella se serve), in modo atomico."""
        if len(data) > MAX_META_BYTES:
            raise WorkspaceError("too_large", name)
        path = self._meta_path(name)
        path.parent.mkdir(exist_ok=True)
        if not self._inside(path.parent.resolve()):
            raise WorkspaceError("outside_root", META_DIR)
        fd, tmp = tempfile.mkstemp(prefix=".studycode-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # -- scrittura (solo in modalità modifica) ----------------------------
    def write_file(self, rel: str, content: str, expected_mtime_ns: int | None,
                   encoding: str = "utf-8") -> dict:
        """Sovrascrive un file ESISTENTE. Rifiuta se è cambiato su disco nel frattempo."""
        path = self.resolve(rel)
        if not path.is_file():
            raise WorkspaceError("not_a_file", rel)
        if expected_mtime_ns is not None and path.stat().st_mtime_ns != expected_mtime_ns:
            raise WorkspaceError("changed_on_disk", rel)
        if encoding not in ("utf-8", "utf-8-sig", "latin-1"):
            encoding = "utf-8"
        data = content.encode(encoding)
        if len(data) > MAX_FILE_BYTES:
            raise WorkspaceError("too_large", f"{len(data)} byte")
        # Scrittura atomica: file temporaneo nella stessa cartella, poi sostituzione.
        fd, tmp = tempfile.mkstemp(prefix=".studycode-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            try:
                os.chmod(tmp, path.stat().st_mode)
            except OSError:
                pass
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return {"path": self.relative(path), "mtime_ns": str(path.stat().st_mtime_ns),
                "size": len(data)}
