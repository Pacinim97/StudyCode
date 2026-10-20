"""Funzioni che l'interfaccia può chiamare (window.pywebview.api.*).

Ogni risposta ha la forma {"ok": true, "data": ...} oppure
{"ok": false, "error": "<codice>", "detail": "..."} così l'interfaccia
può mostrare un messaggio tradotto senza dover interpretare eccezioni.
"""
from __future__ import annotations

import functools
import logging

from .core import annotations as ann_store
from .core.index import Indexer
from .core import sensitive
from .core.flow import Flow
from .core.resolver import Resolver
from .core.workspace import Workspace, WorkspaceError
from .settings import Settings

log = logging.getLogger("studycode")


def _envelope(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return {"ok": True, "data": fn(self, *args, **kwargs)}
        except WorkspaceError as exc:
            return {"ok": False, "error": exc.code, "detail": exc.detail}
        except Exception as exc:  # noqa: BLE001 - mai far cadere l'interfaccia
            log.exception("Errore in %s", fn.__name__)
            return {"ok": False, "error": "internal", "detail": type(exc).__name__}
    return wrapper


class Api:
    def __init__(self, settings: Settings, dialog=None) -> None:
        # Gli attributi con "_" non vengono esposti all'interfaccia.
        self._settings = settings
        self._workspace: Workspace | None = None
        self._edit_mode = False
        self._dialog = dialog  # funzione che apre il selettore cartelle
        self._indexer = Indexer()
        self._resolver: Resolver | None = None
        self._flow: tuple | None = None  # (resolver, versione dell'indice, Flow)

    def _analysis(self) -> bool:
        return bool(self._settings.data.get("analysis_mode"))

    def _writable(self) -> None:
        """Ogni scrittura passa di qui: modalità analisi e sola lettura vengono prima di tutto."""
        if self._analysis():
            raise WorkspaceError("analysis_mode")
        if not self._edit_mode:
            raise WorkspaceError("read_only")

    def _ws(self) -> Workspace:
        if self._workspace is None:
            raise WorkspaceError("no_folder")
        return self._workspace

    def _rel_path(self, rel: str) -> str:
        ws = self._ws()
        return ws.relative(ws.resolve(rel))

    def _res(self) -> Resolver:
        # una nuova cartella crea un nuovo indice: il risolutore lo segue
        if self._resolver is None or self._resolver.ix is not self._indexer.index:
            self._resolver = Resolver(self._indexer.index)
        return self._resolver

    # -- impostazioni -------------------------------------------------------
    @_envelope
    def app_info(self) -> dict:
        from . import __version__
        return {"version": __version__}

    @_envelope
    def get_settings(self) -> dict:
        return self._settings.data

    @_envelope
    def save_settings(self, changes: dict) -> dict:
        changes = {k: v for k, v in (changes or {}).items() if k != "analysis_mode"}  # solo da set_analysis_mode
        return self._settings.update(changes)

    @_envelope
    def set_analysis_mode(self, enabled: bool) -> bool:
        """Modalità analisi: il progetto diventa intoccabile (niente modifica, salvataggi, annotazioni)."""
        on = bool(enabled)
        if on:
            self._edit_mode = False
        self._settings.update({"analysis_mode": on})
        return on

    def _flow_engine(self) -> Flow:
        ws, res = self._ws(), self._res()
        version = self._indexer.index.version
        if self._flow is None or self._flow[0] is not res or self._flow[1] != version:
            def read(path: str):
                got = ws.read_source(path)
                return got[0] if got else None
            self._flow = (res, version, Flow(res, read))
        return self._flow[2]

    @_envelope
    def flow_entries(self) -> list:
        """Punti di ingresso proposti per la vista di flusso (main, script, funzioni che nessuno chiama)."""
        return self._flow_engine().entries()

    @_envelope
    def flow(self, symbol_id: str, group: str = "package", depth: int = 3, probable: bool = False) -> dict:
        """Sequenza dei passi da un punto di ingresso, divisa in corsie per pacchetto o modulo."""
        if not isinstance(symbol_id, str) or "::" not in symbol_id or len(symbol_id) > 1000:
            raise WorkspaceError("bad_request")
        if group not in ("package", "module"):
            raise WorkspaceError("bad_request")
        path_part, qual = symbol_id.split("::", 1)
        path = self._rel_path(path_part)
        engine = self._flow_engine()
        if not qual:
            if self._indexer.index.file(path) is None:
                raise WorkspaceError("not_found", symbol_id)
            return engine.trace(None, path, group, int(depth), bool(probable))
        sym = self._indexer.index.symbol(f"{path}::{qual}")
        if sym is None:
            raise WorkspaceError("not_found", symbol_id)
        return engine.trace(sym, path, group, int(depth), bool(probable))

    @_envelope
    def sensitive_points(self) -> dict:
        self._ws()
        return sensitive.scan(self._res())

    # -- cartella -----------------------------------------------------------
    def _open(self, path: str) -> dict:
        self._workspace = Workspace(path)
        self._edit_mode = False  # ogni nuova cartella parte in sola lettura
        self._settings.update({"last_folder": str(self._workspace.root)})
        self._indexer.start(self._workspace)  # in background
        self._indexer.index.set_annotations(ann_store.load(self._workspace))
        return {"root": str(self._workspace.root), "name": self._workspace.name}

    @_envelope
    def choose_folder(self) -> dict | None:
        if self._dialog is None:
            raise WorkspaceError("no_dialog")
        start = self._settings.data.get("last_folder") or ""
        chosen = self._dialog(start)
        if not chosen:
            return None  # l'utente ha annullato
        return self._open(chosen)

    @_envelope
    def open_last_folder(self) -> dict | None:
        last = self._settings.data.get("last_folder")
        if not last:
            return None
        try:
            return self._open(last)
        except WorkspaceError:
            return None

    @_envelope
    def list_dir(self, rel: str = "") -> list:
        return self._ws().list_dir(rel)

    @_envelope
    def read_file(self, rel: str) -> dict:
        return self._ws().read_file(rel)

    # -- modifica -----------------------------------------------------------
    @_envelope
    def set_edit_mode(self, enabled: bool) -> bool:
        if enabled and self._analysis():
            raise WorkspaceError("analysis_mode")
        self._edit_mode = bool(enabled)
        return self._edit_mode

    @_envelope
    def write_file(self, rel: str, content: str, expected_mtime_ns=None,
                   encoding: str = "utf-8") -> dict:
        self._writable()
        if not isinstance(content, str):
            raise WorkspaceError("bad_request")
        mtime = int(expected_mtime_ns) if expected_mtime_ns is not None else None
        ws = self._ws()
        result = ws.write_file(rel, content, mtime, encoding)
        self._indexer.update_file(ws, result["path"])  # l'indice segue le modifiche
        return result

    # -- indice -------------------------------------------------------------
    @_envelope
    def index_status(self) -> dict:
        self._ws()
        return self._indexer.status()

    @_envelope
    def lookup(self, rel: str, word: str, line: int, col: int) -> dict:
        ws = self._ws()
        path = ws.relative(ws.resolve(rel))
        if not isinstance(word, str) or len(word) > 200:
            raise WorkspaceError("bad_request")
        return self._indexer.index.lookup(path, word, int(line), int(col))

    @_envelope
    def relations_at(self, rel: str, line: int, col: int) -> dict:
        """Collegamenti per la posizione del cursore (definizione, chiamata o funzione corrente)."""
        return self._res().relations_at(self._rel_path(rel), int(line), int(col))

    @_envelope
    def relations(self, symbol_id: str) -> dict:
        """Collegamenti di un simbolo preciso (per esempio per espandere la catena dei chiamanti)."""
        if not isinstance(symbol_id, str) or "::" not in symbol_id or len(symbol_id) > 1000:
            raise WorkspaceError("bad_request")
        path_part, qual = symbol_id.split("::", 1)
        path = self._rel_path(path_part)
        if not qual:
            return self._res().relations(None, path)
        sym = self._indexer.index.symbol(f"{path}::{qual}")
        if sym is None:
            raise WorkspaceError("not_found", symbol_id)
        return self._res().relations(sym, path)

    # -- annotazioni (solo in modalità modifica: scrivono .studycode/annotazioni.json) ---
    @_envelope
    def annotations(self) -> list:
        self._ws()
        return self._indexer.index.annotations

    @_envelope
    def annotate(self, rel: str, line: int, col: int, caller: str, text: str, target_id: str,
                 note: str = "") -> dict:
        self._writable()
        ws = self._ws()
        path = self._rel_path(rel)
        index = self._indexer.index
        if index.symbol(str(target_id)) is None:
            raise WorkspaceError("not_found", str(target_id))
        current = [a for a in index.annotations
                   if not (a["path"] == path and a["caller"] == (caller or "") and a["text"] == text
                           and a["line"] == int(line))]  # una sola annotazione per chiamata
        if len(current) >= ann_store.MAX_ANNOTATIONS:
            raise WorkspaceError("too_large")
        item = ann_store.make(path, line, col, caller, str(text), str(target_id), note)
        current.append(item)
        ann_store.save(ws, current)
        index.set_annotations(current)
        return item

    @_envelope
    def remove_annotation(self, annotation_id: str) -> bool:
        self._writable()
        ws = self._ws()
        index = self._indexer.index
        current = [a for a in index.annotations if a["id"] != annotation_id]
        if len(current) == len(index.annotations):
            raise WorkspaceError("not_found", str(annotation_id))
        ann_store.save(ws, current)
        index.set_annotations(current)
        return True

    @_envelope
    def search_symbols(self, query: str, limit: int = 40) -> list:
        """Per scegliere la destinazione di un'annotazione: funzioni, metodi, classi, costanti."""
        self._ws()
        q = (query or "").strip().lower()
        if len(q) > 200:
            raise WorkspaceError("bad_request")
        found = []
        for fi in self._indexer.index.all_files():
            for s in fi.symbols:
                if s.kind not in ("function", "method", "class", "variable"):
                    continue
                name, qual = s.name.lower(), s.qualname.lower()
                if not q or q in qual or q in s.path.lower():
                    rank = 0 if name == q else 1 if name.startswith(q) else 2 if q in qual else 3
                    found.append((rank, len(qual), s.path, s.line, s))
        found.sort(key=lambda r: r[:4])
        from .core.index import _brief
        return [_brief(r[4]) for r in found[: max(1, min(int(limit), 100))]]

    @_envelope
    def outline(self, rel: str) -> list:
        ws = self._ws()
        return self._indexer.index.outline(ws.relative(ws.resolve(rel)))
