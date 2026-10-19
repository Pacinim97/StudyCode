"""Risolutore: collega ogni chiamata alla funzione, al metodo o alla classe che esegue.

Ogni collegamento ha un grado di affidabilità:
- certain   (certo): la definizione è determinata dal codice stesso, per esempio
            un import, una funzione dello stesso file, self.metodo() nella classe
            o nelle sue classi base, Classe.metodo(), modulo.funzione();
- probable  (probabile): solo un nome uguale; può essere uno dei candidati,
            per esempio oggetto.metodo() quando non si conosce il tipo di oggetto;
- external  (esterna): viene da Python o da una libreria fuori dal progetto;
- unknown   (sconosciuta): non trovata da nessuna parte.

Le risposte sono messe in cache e la cache si svuota da sola quando l'indice
cambia (per esempio dopo un salvataggio).
"""
from __future__ import annotations

import builtins
import re
import sys
import threading
from dataclasses import dataclass, field

from .index import ProjectIndex, _brief, resolve_import
from .model import CLASS, FUNCTION, METHOD, Call, FileIndex, Symbol

CERTAIN, PROBABLE, EXTERNAL, UNKNOWN = "certain", "probable", "external", "unknown"
_RANK = {CERTAIN: 0, PROBABLE: 1, EXTERNAL: 2, UNKNOWN: 3}
BUILTINS = frozenset(dir(builtins))
_STDLIB = frozenset(getattr(sys, "stdlib_module_names", ())) | {"os", "sys", "typing"}
CALLABLE = (CLASS, FUNCTION, METHOD)
_DOTTED = re.compile(r"^[A-Za-z_]\w*(\.[A-Za-z_]\w*)*$")
_CONSTRUCTED = re.compile(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\(.*\)$")
MAX_CANDIDATES = 8
MAX_CALLERS = 300


@dataclass
class Resolution:
    targets: list[Symbol] = field(default_factory=list)
    confidence: str = UNKNOWN
    label: str | None = None   # per le chiamate esterne o sconosciute: "print", "os.path.join"


def _visible(import_scope: str, scope: str) -> bool:
    return not import_scope or scope == import_scope or scope.startswith(import_scope + ".")


class Resolver:
    def __init__(self, index: ProjectIndex) -> None:
        self.ix = index
        self._lock = threading.RLock()
        self._version = -1
        self._reset()

    def _reset(self) -> None:
        self._cache: dict[tuple, Resolution] = {}
        self._qual: dict[str, dict[str, Symbol]] = {}
        self._modules: dict[str, list[FileIndex]] | None = None
        self._module_cache: dict[str, FileIndex | None] = {}

    def _fresh(self) -> None:
        if self._version != self.ix.version:
            self._reset()
            self._version = self.ix.version

    # -- tabelle di appoggio ----------------------------------------------------
    def _by_qual(self, fi: FileIndex) -> dict[str, Symbol]:
        table = self._qual.get(fi.path)
        if table is None:
            table = {}
            for s in fi.symbols:
                table.setdefault(s.qualname, s)
            self._qual[fi.path] = table
        return table

    def module_file(self, name: str) -> FileIndex | None:
        """Il file del progetto che corrisponde a un modulo ('pkg.util'), se esiste."""
        if not name:
            return None
        if name in self._module_cache:
            return self._module_cache[name]
        if self._modules is None:
            self._modules = {}
            for fi in self.ix.all_files():
                if fi.module:
                    self._modules.setdefault(fi.module, []).append(fi)
        found = self._match_module(name)
        if found is None:
            # La cartella aperta può essere il pacchetto stesso: aprendo ".../pip" i moduli
            # si chiamano "_internal.utils", ma il codice importa "pip._internal.utils".
            parts = name.split(".")
            if parts[0] not in _STDLIB:
                root = self.ix.root_name.lower()
                order = sorted(range(1, len(parts)),
                               key=lambda k: (parts[k - 1].lower() != root, k))
                for k in order:
                    found = self._match_module(".".join(parts[k:]), allow_suffix=False)
                    if found is not None:
                        break
        self._module_cache[name] = found
        return found

    def _match_module(self, name: str, allow_suffix: bool = True) -> FileIndex | None:
        exact = self._modules.get(name)
        if exact:
            return min(exact, key=lambda f: len(f.path))
        if not allow_suffix:
            return None
        # il progetto può stare in una sottocartella: "src.pkg.util" vale per "pkg.util"
        suffix = "." + name
        cands = [f for m, fs in self._modules.items() if m.endswith(suffix) for f in fs]
        if cands:
            return min(cands, key=lambda f: (len(f.module or ""), f.path))
        return None

    # -- nomi -------------------------------------------------------------------
    def _resolve_name(self, fi: FileIndex, name: str, scope: str, depth: int = 0) -> list[Symbol]:
        """Cosa indica `name` scritto dentro `scope` nel file `fi`."""
        if depth > 5:
            return []
        q = self._by_qual(fi)
        # 1) funzioni e classi annidate, dalla più interna verso l'esterno
        parts = scope.split(".") if scope else []
        for i in range(len(parts), 0, -1):
            prefix = ".".join(parts[:i])
            owner = q.get(prefix)
            if owner is not None and owner.kind == CLASS and prefix != scope:
                continue  # i nomi definiti in una classe non si vedono dai suoi metodi
            s = q.get(f"{prefix}.{name}")
            if s is not None and s.kind in CALLABLE:
                return [s]
        # 2) livello di modulo: vince l'ultima tra definizione e import
        best: tuple[int, list[Symbol]] | None = None
        top = q.get(name)
        if top is not None and not top.parent and top.kind in CALLABLE:
            best = (top.line, [top])
        for imp in fi.imports:
            if not _visible(imp.scope, scope):
                continue
            if imp.bound == name:
                got = self._follow_import(fi, imp, depth)
            elif imp.bound == "*":
                target = self._import_target(fi, imp)
                got = self._resolve_name(target, name, "", depth + 1) if target else []
            else:
                continue
            if got and (best is None or imp.line >= best[0]):
                best = (imp.line, got)
        return best[1] if best else []

    def _import_target(self, fi: FileIndex, imp) -> FileIndex | None:
        absolute = resolve_import(imp, fi)
        if not absolute:
            return None
        if imp.kind == "from" and imp.name and imp.name != "*":
            absolute = absolute.rsplit(".", 1)[0] if "." in absolute else ""
        return self.module_file(absolute)

    def _follow_import(self, fi: FileIndex, imp, depth: int) -> list[Symbol]:
        if imp.kind != "from" or not imp.name or imp.name == "*":
            return []
        target = self._import_target(fi, imp)
        if target is None:
            return []
        # nel modulo di destinazione il nome può essere a sua volta importato (re-export)
        return self._resolve_name(target, imp.name, "", depth + 1)

    def _external_import(self, fi: FileIndex, name: str, scope: str) -> str | None:
        for imp in fi.imports:
            if imp.bound == name and _visible(imp.scope, scope):
                absolute = resolve_import(imp, fi)
                if absolute and self._import_target(fi, imp) is None:
                    return absolute
        return None

    def _module_for(self, fi: FileIndex, dotted: str, scope: str):
        """Se `dotted` è un modulo importato: ("project", file) oppure ("external", nome)."""
        head, _, rest = dotted.partition(".")
        for imp in fi.imports:
            if imp.bound != head or not _visible(imp.scope, scope):
                continue
            if imp.kind == "import":
                base = head if imp.bound == imp.module.split(".")[0] else imp.module
            else:
                base = resolve_import(imp, fi)
                if not base:
                    continue
            full = base + ("." + rest if rest else "")
            target = self.module_file(full)
            if target is not None:
                return ("project", target)
            if imp.kind == "import" or self.module_file(full.rsplit(".", 1)[0]) is None:
                return ("external", full)
            return None  # "from pkg import Classe": non è un modulo
        return None

    def _resolve_dotted(self, fi: FileIndex, dotted: str, scope: str, depth: int = 0) -> list[Symbol]:
        if depth > 5:
            return []
        if "." not in dotted:
            return self._resolve_name(fi, dotted, scope)
        head, _, last = dotted.rpartition(".")
        mod = self._module_for(fi, head, scope)
        if mod and mod[0] == "project":
            return self._resolve_name(mod[1], last, "", depth + 1)
        out: list[Symbol] = []
        for owner in self._resolve_dotted(fi, head, scope, depth + 1):
            if owner.kind == CLASS:
                out += self._find_member(owner, last)
        return out

    def _type_of(self, fi: FileIndex, var: str, scope: str, line: int) -> list[Symbol]:
        """Le classi che una variabile contiene, se il codice lo dice (costruttore o annotazione)."""
        parts = scope.split(".") if scope else []
        for i in range(len(parts), -1, -1):
            sc = ".".join(parts[:i])
            hints = [a for a in fi.assigns if a.scope == sc and a.name == var and a.line <= line]
            if not hints:
                continue
            hint = max(hints, key=lambda a: a.line)  # l'ultima assegnazione prima della chiamata
            return [s for s in self._resolve_dotted(fi, hint.value, sc) if s.kind == CLASS]
        return []

    # -- classi -----------------------------------------------------------------
    def bases(self, cls: Symbol) -> list[Symbol]:
        fi = self.ix.file(cls.path)
        if fi is None:
            return []
        out = []
        for base in cls.bases:
            if _DOTTED.match(base):
                out += [s for s in self._resolve_dotted(fi, base, cls.parent) if s.kind == CLASS]
        return out

    def _find_member(self, cls: Symbol, name: str, depth: int = 0, seen=None) -> list[Symbol]:
        """Il metodo `name` della classe o, se manca, della prima classe base che lo ha."""
        seen = seen or set()
        if depth > 8 or cls.id in seen:
            return []
        seen.add(cls.id)
        fi = self.ix.file(cls.path)
        if fi is None:
            return []
        s = self._by_qual(fi).get(f"{cls.qualname}.{name}")
        if s is not None:
            return [s]
        for base in self.bases(cls):
            got = self._find_member(base, name, depth + 1, seen)
            if got:
                return got
        return []

    # -- chiamate -----------------------------------------------------------------
    def caller_of(self, call: Call) -> Symbol | None:
        if not call.caller:
            return None
        fi = self.ix.file(call.path)
        if fi is None:
            return None
        same = [s for s in fi.symbols if s.qualname == call.caller]
        if len(same) > 1:  # ridefinizioni: quella che contiene la chiamata
            same = [s for s in same if s.contains(call.line, call.col)] or same
        return same[0] if same else None

    def resolve(self, call: Call) -> Resolution:
        with self._lock:
            self._fresh()
            key = (call.path, call.line, call.col, call.text)
            res = self._cache.get(key)
            if res is None:
                fi = self.ix.file(call.path)
                res = self._resolve(fi, call) if fi is not None else Resolution(label=call.text)
                self._cache[key] = res
            return res

    def _probable(self, name: str, kinds, top_level: bool = False, label: str | None = None) -> Resolution:
        cands = [s for s in self.ix.definitions(name) if s.kind in kinds and (not top_level or not s.parent)]
        if not cands:
            return Resolution([], UNKNOWN, label or name)
        cands.sort(key=lambda s: (s.path, s.line))
        return Resolution(cands[:MAX_CANDIDATES], PROBABLE, None)

    def _resolve(self, fi: FileIndex, call: Call) -> Resolution:
        name, recv, scope = call.name, call.receiver, call.caller
        if not name:
            return Resolution([], UNKNOWN, call.text)

        if recv is None:  # nome semplice: saluta(...)
            got = self._resolve_name(fi, name, scope)
            if got:
                return Resolution(got, CERTAIN)
            caller = self.caller_of(call)
            if caller is not None and caller.kind == METHOD and "classmethod" in caller.decorators \
                    and caller.params and name == caller.params[0]:  # cls(...) in un classmethod
                cls = self._by_qual(fi).get(caller.parent)
                if cls is not None:
                    return Resolution([cls], CERTAIN)
            ext = self._external_import(fi, name, scope)
            if ext:
                return Resolution([], EXTERNAL, ext)
            if name in BUILTINS:
                return Resolution([], EXTERNAL, name)
            return self._probable(name, (FUNCTION, CLASS), top_level=True)

        caller = self.caller_of(call)
        q = self._by_qual(fi)
        in_method = caller is not None and caller.kind == METHOD
        if recv is None or "." not in recv:
            typed = self._type_of(fi, recv, scope, call.line) if recv else []
            if typed:  # c = Carrello() ... c.aggiungi()  /  animale: Cane ... animale.parla()
                for cls in typed:
                    got = self._find_member(cls, name)
                    if got:
                        return Resolution(got, CERTAIN)
        if in_method and caller.params and "staticmethod" not in caller.decorators \
                and recv == caller.params[0]:  # self.metodo() / cls.metodo()
            cls = q.get(caller.parent)
            if cls is not None and cls.kind == CLASS:
                got = self._find_member(cls, name)
                if got:
                    return Resolution(got, CERTAIN)
            return self._probable(name, (METHOD,), label=call.text)
        if recv == "super()" and in_method:
            cls = q.get(caller.parent)
            if cls is not None:
                for base in self.bases(cls):
                    got = self._find_member(base, name)
                    if got:
                        return Resolution(got, CERTAIN)
            return Resolution([], EXTERNAL, call.text)

        if _DOTTED.match(recv):
            mod = self._module_for(fi, recv, scope)
            if mod is not None:  # modulo.funzione()
                if mod[0] == "external":
                    return Resolution([], EXTERNAL, f"{mod[1]}.{name}")
                got = self._resolve_name(mod[1], name, "")
                if got:
                    return Resolution(got, CERTAIN)
                return Resolution([], UNKNOWN, call.text)
            owners = [o for o in self._resolve_dotted(fi, recv, scope) if o.kind == CLASS]
            for owner in owners:  # Classe.metodo()
                got = self._find_member(owner, name)
                if got:
                    return Resolution(got, CERTAIN)
            head = recv.split(".")[0]
            if head in BUILTINS and head not in q:  # str.join(), dict.fromkeys()...
                return Resolution([], EXTERNAL, call.text)
        made = _CONSTRUCTED.match(recv)
        if made:  # Classe(...).metodo(): l'oggetto è appena stato creato da quella classe
            for owner in self._resolve_dotted(fi, made.group(1), scope):
                if owner.kind == CLASS:
                    got = self._find_member(owner, name)
                    if got:
                        return Resolution(got, CERTAIN)
        # oggetto.metodo(): il tipo dell'oggetto non è noto
        return self._probable(name, (METHOD, FUNCTION), label=call.text)

    # -- relazioni ------------------------------------------------------------------
    def callers(self, target: Symbol) -> list[dict]:
        """Le funzioni (o il codice di modulo) che chiamano `target`, raggruppate."""
        accept = {target.id}
        names = {target.name}
        if target.kind == METHOD and target.name == "__init__":
            fi = self.ix.file(target.path)
            cls = self._by_qual(fi).get(target.parent) if fi else None
            if cls is not None:  # Classe(...) esegue Classe.__init__
                accept.add(cls.id)
                names.add(cls.name)
        for fi in self.ix.all_files():  # "from x import formatta as fmt": le chiamate si chiamano fmt
            for imp in fi.imports:
                if imp.name in names and imp.bound != imp.name:
                    names.add(imp.bound)
        groups: dict[str, dict] = {}
        for name in names:
            for call in self.ix.calls_named(name):
                res = self.resolve(call)
                if not any(t.id in accept for t in res.targets):
                    continue
                who = self.caller_of(call)
                key = who.id if who else f"{call.path}::"
                group = groups.get(key)
                if group is None:
                    if len(groups) >= MAX_CALLERS:
                        continue
                    group = groups[key] = {
                        "caller": _brief(who) if who else self.module_brief(call.path),
                        "confidence": res.confidence, "sites": []}
                group["sites"].append(_site(call))
                if _RANK[res.confidence] < _RANK[group["confidence"]]:
                    group["confidence"] = res.confidence
        return sorted(groups.values(), key=lambda g: (_RANK[g["confidence"]], g["caller"]["path"],
                                                      g["caller"]["line"]))

    def callees(self, path: str, scope_symbol: Symbol | None) -> list[dict]:
        """Cosa chiama una funzione (o il codice a livello di modulo se scope_symbol è None)."""
        fi = self.ix.file(path)
        if fi is None:
            return []
        qual = scope_symbol.qualname if scope_symbol else ""
        groups: dict[str, dict] = {}
        for call in fi.calls:
            if call.caller != qual:
                continue
            if scope_symbol is not None and not scope_symbol.contains(call.line, call.col):
                continue
            res = self.resolve(call)
            if res.targets:
                key = "|".join(t.id for t in res.targets[:3])
                entry = {"targets": [_brief(t) for t in res.targets], "label": None}
            else:
                key = "ext:" + (res.label or call.text)
                entry = {"targets": [], "label": res.label or call.text}
            group = groups.get(key)
            if group is None:
                group = groups[key] = dict(entry, confidence=res.confidence, sites=[])
            group["sites"].append(_site(call))
        return sorted(groups.values(), key=lambda g: (_RANK[g["confidence"]], g["sites"][0]["line"]))

    def importers(self, path: str) -> list[dict]:
        """I file che importano il modulo `path`."""
        target = self.ix.file(path)
        if target is None or not target.module:
            return []
        out: dict[str, dict] = {}
        for fi in self.ix.all_files():
            if fi.path == path:
                continue
            for imp in fi.imports:
                absolute = resolve_import(imp, fi)
                if not absolute:
                    continue
                names = [absolute]
                if imp.kind == "from" and "." in absolute:
                    names.append(absolute.rsplit(".", 1)[0])
                if any(self.module_file(n) is target for n in names):
                    entry = out.setdefault(fi.path, {"caller": self.module_brief(fi.path), "sites": [],
                                                     "confidence": CERTAIN})
                    entry["sites"].append({"path": fi.path, "line": imp.line, "col": imp.col,
                                           "end_col": imp.col, "text": _import_text(imp)})
                    break
        return sorted(out.values(), key=lambda e: e["caller"]["path"])

    def module_brief(self, path: str) -> dict:
        fi = self.ix.file(path)
        return {"id": f"{path}::", "name": path.rsplit("/", 1)[-1], "qualname": "",
                "kind": "module", "path": path, "line": 1, "col": 1, "end_line": 1, "end_col": 1,
                "name_line": 1, "name_col": 1, "signature": (fi.module if fi else None) or path,
                "doc": None, "parent": ""}

    def relations(self, focus: Symbol | None, path: str) -> dict:
        with self._lock:
            self._fresh()
            if focus is None:
                return {"focus": self.module_brief(path), "callers": [], "importers": self.importers(path),
                        "callees": self.callees(path, None)}
            return {"focus": _brief(focus), "callers": self.callers(focus), "importers": [],
                    "callees": self.callees(focus.path, focus) if focus.kind in CALLABLE else []}

    def relations_at(self, path: str, line: int, col: int) -> dict:
        """Relazioni per la posizione del cursore: definizione, chiamata o funzione corrente."""
        with self._lock:
            self._fresh()
            fi = self.ix.file(path)
            if fi is None:
                return {"indexed": False}
            # 1) il cursore è sul nome di una definizione
            for s in fi.symbols:
                if s.kind in CALLABLE and s.name_line == line and s.name_col <= col <= s.name_col + len(s.name):
                    return dict(self.relations(s, path), indexed=True, reason="definition")
            # 2) il cursore è su una chiamata
            hits = [c for c in fi.calls if c.line == line and c.col <= col <= c.end_col]
            if hits:
                call = max(hits, key=lambda c: c.col)  # la più interna
                res = self.resolve(call)
                if res.targets:
                    out = self.relations(res.targets[0], res.targets[0].path)
                    out.update(indexed=True, reason="call", confidence=res.confidence,
                               candidates=[_brief(t) for t in res.targets] if len(res.targets) > 1 else [],
                               site=_site(call))
                    return out
                return {"indexed": True, "reason": "external", "confidence": res.confidence,
                        "label": res.label or call.text, "site": _site(call)}
            # 3) la funzione o classe in cui si trova il cursore, altrimenti il modulo
            scope = self.ix.scope_at(path, line, col)
            return dict(self.relations(scope, path), indexed=True, reason="scope" if scope else "module")


def _site(call: Call) -> dict:
    return {"path": call.path, "line": call.line, "col": call.col, "end_col": call.end_col, "text": call.text}


def _import_text(imp) -> str:
    if imp.kind == "import":
        return f"import {imp.module}" + (f" as {imp.bound}" if imp.bound != imp.module.split(".")[0] else "")
    alias = f" as {imp.bound}" if imp.name and imp.bound != imp.name else ""
    return f"from {imp.module} import {imp.name}{alias}"
