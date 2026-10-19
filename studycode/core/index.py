"""Indice del progetto: raccoglie i FileIndex di tutti i file e risponde alle domande
dell'interfaccia ("dov'è definito questo nome?", "in quale funzione sono?").

L'indice si costruisce in un thread separato (Indexer), così l'app resta usabile
mentre lavora, e si aggiorna un file alla volta dopo ogni salvataggio.

Uso da terminale, per vedere cosa ha capito l'indice di un progetto:
    python -m studycode.core.index CARTELLA [--file percorso/relativo.py]
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict

from .model import CLASS, FUNCTION, METHOD, FileIndex, Symbol
from .parsers import ParserUnavailable, get_parser, supported_languages
from .workspace import Workspace, language_for

SCOPE_KINDS = (CLASS, FUNCTION, METHOD)
MAX_RESULTS = 30


class ProjectIndex:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.files: dict[str, FileIndex] = {}
        self._by_name: dict[str, list[Symbol]] = defaultdict(list)
        self._calls_by_name: dict[str, list] = defaultdict(list)
        self._refs_by_name: dict[str, list] = defaultdict(list)
        self.version = 0   # cresce a ogni modifica: chi tiene una cache la svuota
        self.root_name = ""  # nome della cartella aperta: spesso è anche il nome del pacchetto
        self.annotations: list[dict] = []  # collegamenti indicati dall'utente (vedi annotations.py)

    # -- aggiornamento -----------------------------------------------------
    def set_file(self, fi: FileIndex) -> None:
        with self._lock:
            self.remove_file(fi.path)
            self.files[fi.path] = fi
            for sym in fi.symbols:
                self._by_name[sym.name].append(sym)
            for call in fi.calls:
                if call.name:
                    self._calls_by_name[call.name].append(call)
            for ref in fi.refs:
                self._refs_by_name[ref.name].append(ref)
            self.version += 1

    def set_annotations(self, annotations: list[dict]) -> None:
        with self._lock:
            self.annotations = list(annotations)
            self.version += 1

    def remove_file(self, path: str) -> None:
        with self._lock:
            old = self.files.pop(path, None)
            if old is None:
                return
            for table, items in ((self._by_name, old.symbols), (self._calls_by_name, old.calls),
                                 (self._refs_by_name, old.refs)):
                for name in {getattr(i, "name", None) for i in items}:
                    bucket = table.get(name)
                    if bucket:
                        bucket[:] = [x for x in bucket if x.path != path]
                        if not bucket:
                            del table[name]
            self.version += 1

    # -- domande -------------------------------------------------------------
    def file(self, path: str) -> FileIndex | None:
        with self._lock:
            return self.files.get(path)

    def all_files(self) -> list[FileIndex]:
        with self._lock:
            return list(self.files.values())

    def definitions(self, name: str) -> list[Symbol]:
        with self._lock:
            return list(self._by_name.get(name, ()))

    def calls_named(self, name: str) -> list:
        with self._lock:
            return list(self._calls_by_name.get(name, ()))

    def refs_named(self, name: str) -> list:
        with self._lock:
            return list(self._refs_by_name.get(name, ()))

    def symbol(self, symbol_id: str) -> Symbol | None:
        path = symbol_id.split("::", 1)[0]
        fi = self.file(path)
        if fi is None:
            return None
        return next((s for s in fi.symbols if s.id == symbol_id), None)

    def scope_at(self, path: str, line: int, col: int) -> Symbol | None:
        """La funzione, il metodo o la classe più interna che contiene la posizione."""
        fi = self.file(path)
        if fi is None:
            return None
        best = None
        for sym in fi.symbols:
            if sym.kind in SCOPE_KINDS and sym.contains(line, col):
                if best is None or (sym.line, sym.col) >= (best.line, best.col):
                    best = sym
        return best

    def lookup(self, path: str, word: str, line: int, col: int) -> dict:
        """Tutto ciò che l'indice sa del nome sotto il cursore."""
        fi = self.file(path)
        scope = self.scope_at(path, line, col)
        result = {
            "word": word,
            "indexed": fi is not None,
            "scope": _brief(scope) if scope else None,
            "imports": [],
            "definitions": [],
            "more": 0,
        }
        if not word:
            return result

        imports = [i for i in (fi.imports if fi else []) if i.bound == word]
        result["imports"] = [i.to_dict() for i in imports]
        targets = set()
        for imp in imports:
            absolute = resolve_import(imp, fi)
            if absolute:
                targets.add(absolute)

        # "from x import Saluto as S": sotto il cursore c'è S, ma la definizione si chiama Saluto
        names = [word] + sorted({i.name for i in imports if i.name and i.name not in ("*", word)})
        ranked = []
        seen = set()
        for name in names:
            for sym in self.definitions(name):
                if sym.id in seen:
                    continue
                seen.add(sym.id)
                if sym.path == path and sym.name_line == line and sym.name_col <= col <= sym.name_col + len(sym.name):
                    match, rank = "here", 0
                elif targets and self._from_import(sym, name, targets):
                    match, rank = "import", 1
                elif sym.path == path and name == word:
                    match, rank = "same_file", 2
                elif name == word:
                    match, rank = "name", 3
                else:
                    continue  # nome originale di un alias trovato solo per omonimia: non utile
                ranked.append((rank, sym.path != path, sym.path, sym.line, match, sym))
        ranked.sort(key=lambda r: r[:4])
        result["definitions"] = [dict(_brief(r[5]), match=r[4]) for r in ranked[:MAX_RESULTS]]
        result["more"] = max(0, len(ranked) - MAX_RESULTS)
        return result

    def _from_import(self, sym: Symbol, word: str, targets: set[str]) -> bool:
        fi = self.file(sym.path)
        module = fi.module if fi else None
        if not module or sym.parent:
            return False
        for target in targets:
            # "from pkg.util import saluta" -> target "pkg.util.saluta"
            owner = target.rsplit(".", 1)[0] if target.endswith("." + word) else target
            if _module_matches(module, owner):
                return True
        return False

    def outline(self, path: str) -> list[dict]:
        fi = self.file(path)
        return [_brief(s) for s in fi.symbols] if fi else []

    def stats(self) -> dict:
        with self._lock:
            files = list(self.files.values())
        return {
            "files": len(files),
            "symbols": sum(len(f.symbols) for f in files),
            "calls": sum(len(f.calls) for f in files),
            "imports": sum(len(f.imports) for f in files),
            "lines": sum(f.lines for f in files),
            "files_with_errors": sum(1 for f in files if f.errors),
        }


def resolve_import(imp, fi: FileIndex | None) -> str | None:
    """Nome assoluto di ciò che un import porta nel file (per "from" include il nome).

    Gli import relativi (".util", "..") vengono risolti rispetto al modulo del file.
    """
    module = imp.module
    if module.startswith("."):
        if fi is None or not fi.module:
            return None
        level = len(module) - len(module.lstrip("."))
        rest = module[level:]
        package = fi.module.split(".")
        if not fi.path.endswith("__init__.py"):
            package = package[:-1]          # un modulo normale: il pacchetto è la cartella
        if level - 1 > len(package):
            return None
        base = package[: len(package) - (level - 1)]
        module = ".".join(p for p in (*base, rest) if p)
    if imp.kind == "from" and imp.name and imp.name != "*":
        return f"{module}.{imp.name}" if module else imp.name
    return module or None


def _module_matches(module: str, wanted: str) -> bool:
    """'progetto.pkg.util' corrisponde a 'pkg.util' (il progetto può stare in una sottocartella)."""
    return module == wanted or module.endswith("." + wanted)


def _brief(sym: Symbol) -> dict:
    return {
        "id": sym.id, "name": sym.name, "qualname": sym.qualname, "kind": sym.kind,
        "path": sym.path, "line": sym.line, "col": sym.col,
        "end_line": sym.end_line, "end_col": sym.end_col,
        "name_line": sym.name_line, "name_col": sym.name_col,
        "signature": sym.signature, "doc": sym.doc, "parent": sym.parent,
    }


class Indexer:
    """Costruisce l'indice in un thread. Aprire un'altra cartella annulla il lavoro in corso."""

    def __init__(self) -> None:
        self.index = ProjectIndex()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._status = {"state": "idle"}

    def start(self, ws: Workspace) -> None:
        self._cancel.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._cancel = threading.Event()
        self.index = ProjectIndex()
        self.index.root_name = ws.root.name
        with self._lock:
            self._status = {"state": "running", "done": 0, "total": 0, "failed": 0, "started": time.time()}
        self._thread = threading.Thread(target=self._run, args=(ws, self.index, self._cancel),
                                        name="studycode-indexer", daemon=True)
        self._thread.start()

    def wait(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _set(self, **changes) -> None:
        with self._lock:
            self._status.update(changes)

    def _run(self, ws: Workspace, index: ProjectIndex, cancel: threading.Event) -> None:
        languages = set(supported_languages())
        try:
            files = [p for p in ws.iter_files() if language_for(p.rsplit("/", 1)[-1]) in languages]
            self._set(total=len(files))
            failed = 0
            for n, rel in enumerate(files, 1):
                if cancel.is_set():
                    return
                try:
                    fi = parse_file(ws, rel)
                    if fi is not None:
                        index.set_file(fi)
                except ParserUnavailable:
                    raise
                except Exception:  # noqa: BLE001 - un file strano non ferma l'indice
                    failed += 1
                self._set(done=n, failed=failed)
            if not cancel.is_set():
                with self._lock:
                    elapsed = time.time() - self._status.get("started", time.time())
                    self._status.update(state="done", ms=int(elapsed * 1000))
        except ParserUnavailable as exc:
            self._set(state="unavailable", detail=str(exc))
        except Exception as exc:  # noqa: BLE001
            self._set(state="error", detail=type(exc).__name__)

    def update_file(self, ws: Workspace, rel: str) -> None:
        """Rianalizza un solo file (dopo un salvataggio)."""
        try:
            fi = parse_file(ws, rel)
        except Exception:  # noqa: BLE001
            return
        if fi is not None:
            self.index.set_file(fi)

    def status(self) -> dict:
        with self._lock:
            out = {k: v for k, v in self._status.items() if k != "started"}
        out.update(self.index.stats())
        return out


MAX_LINE_FOR_INDEX = 3000


def is_generated(rel: str, text: str) -> bool:
    """File minificati o generati (es. vendor/*.min.js, bundle): righe lunghissime."""
    name = rel.rsplit("/", 1)[-1].lower()
    if name.endswith((".min.js", ".min.mjs", ".bundle.js")):
        return True
    return any(len(line) > MAX_LINE_FOR_INDEX for line in text.split("\n", 2000)[:2000])


def parse_file(ws: Workspace, rel: str) -> FileIndex | None:
    parser = get_parser(language_for(rel.rsplit("/", 1)[-1]))
    if parser is None:
        return None
    src = ws.read_source(rel)
    if src is None:
        return None
    text, mtime_ns, size = src
    if is_generated(rel, text):
        return None  # minificato o generato: si può leggere, ma non è codice da studiare
    fi = parser.parse(text, rel)
    fi.mtime_ns, fi.size = mtime_ns, size
    return fi


def _main(argv: list[str] | None = None) -> None:
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Mostra cosa ha capito l'indice di StudyCode")
    ap.add_argument("folder")
    ap.add_argument("--file", help="elenca i simboli di un file (percorso relativo)")
    args = ap.parse_args(argv)
    ws = Workspace(args.folder)
    indexer = Indexer()
    indexer.start(ws)
    indexer.wait()
    print(json.dumps(indexer.status(), indent=2, ensure_ascii=False))
    if args.file:
        fi = indexer.index.file(args.file.replace("\\", "/"))
        if fi is None:
            print("File non indicizzato:", args.file)
            return
        print(json.dumps(fi.summary(), ensure_ascii=False))
        for s in fi.symbols:
            print(f"{s.line:>5}  {s.kind:<9} {s.qualname}   {s.signature or ''}")
        for c in fi.calls:
            print(f"{c.line:>5}  chiama    {c.text}   (da {c.caller or '<modulo>'})")


if __name__ == "__main__":
    _main()
