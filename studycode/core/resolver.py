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
import posixpath
import re
import sys
import threading
from dataclasses import dataclass, field

from .index import SCOPE_KINDS, ProjectIndex, _brief, resolve_import
from .model import ATTRIBUTE, CLASS, FUNCTION, METHOD, VARIABLE, Call, FileIndex, Symbol
from .parsers.javascript import JS_GLOBALS

CERTAIN, PROBABLE, EXTERNAL, UNKNOWN = "certain", "probable", "external", "unknown"
DYNAMIC = "dynamic"      # il destinatario si conosce solo quando il programma gira: getattr(o, n)()
ANNOTATED = "annotated"  # indicato dall'utente con un'annotazione (.studycode/annotazioni.json)
_REL_RANK = {"creata_da": 0, "decorata_da": 1, "estende": 2, "chiama": 3, "usa": 4,
             "crea": 0, "decora": 1, "estesa_da": 2, "chiamata_da": 3, "usata_da": 4, "importa": 5}
_RANK = {CERTAIN: 0, ANNOTATED: 1, PROBABLE: 2, DYNAMIC: 3, EXTERNAL: 4, UNKNOWN: 5}
BUILTINS = frozenset(dir(builtins))
_STDLIB = frozenset(getattr(sys, "stdlib_module_names", ())) | {"os", "sys", "typing"}
CALLABLE = (CLASS, FUNCTION, METHOD)
NODES = (CLASS, FUNCTION, METHOD, VARIABLE)  # cosa può indicare un nome di primo livello
_DOTTED = re.compile(r"^[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*)*$")
_JS_EXTS = ("", ".js", ".mjs", ".cjs", ".jsx", "/index.js", "/index.mjs", "/index.cjs", "/index.jsx")
_INIT_NAMES = ("__init__", "constructor")
_IDENT = re.compile(r"^[A-Za-z_$][\w$]*$")
_MAX_DEPTH = 12
MAX_CANDIDATES = 8
MAX_CALLERS = 300


@dataclass
class Resolution:
    targets: list[Symbol] = field(default_factory=list)
    confidence: str = UNKNOWN
    label: str | None = None   # per le chiamate esterne o sconosciute: "print", "os.path.join"
    annotation: str | None = None  # id dell'annotazione che ha deciso il collegamento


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
        self._decorated: dict[str, list] | None = None   # nome del decoratore -> simboli decorati
        self._ret_cache: dict[str, list] = {}             # funzione -> classi che restituisce
        self._ret_busy: set[str] = set()
        self._annotations: dict[tuple, list] | None = None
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

    def js_target(self, fi: FileIndex, spec: str | None) -> FileIndex | None:
        """'./moduloA.js', '../util', './lib' -> il file del progetto (estensione e index.js opzionali)."""
        if not spec or not spec.startswith((".", "/")):
            return None  # pacchetto npm o modulo di Node: esterno
        base = spec.lstrip("/") if spec.startswith("/") else posixpath.join(posixpath.dirname(fi.path), spec)
        base = posixpath.normpath(base)
        if base.startswith(".."):
            return None
        for ext in _JS_EXTS:
            target = self.ix.file(base + ext)
            if target is not None:
                return target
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
        if top is not None and not top.parent and top.kind in NODES:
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
        if fi.language == "javascript":
            return fi if imp.kind == "alias" else self.js_target(fi, imp.module)
        absolute = resolve_import(imp, fi)
        if not absolute:
            return None
        if imp.kind == "from" and imp.name and imp.name != "*":
            absolute = absolute.rsplit(".", 1)[0] if "." in absolute else ""
        return self.module_file(absolute)

    def _follow_import(self, fi: FileIndex, imp, depth: int) -> list[Symbol]:
        if fi.language == "javascript":
            if imp.kind == "alias":  # export { a as b } / export default a
                return self._resolve_name(fi, imp.name, "", depth + 1)
            target = self.js_target(fi, imp.module)
            if target is None:
                return []
            if imp.kind == "import":  # import * as ns / const x = require(): x() è l'export default
                return self._resolve_name(target, "default", "", depth + 1)
            if imp.name == "*":
                return []
            return self._resolve_name(target, imp.name, "", depth + 1)
        if imp.kind != "from" or not imp.name or imp.name == "*":
            return []
        target = self._import_target(fi, imp)
        if target is None:
            return []
        # nel modulo di destinazione il nome può essere a sua volta importato (re-export)
        return self._resolve_name(target, imp.name, "", depth + 1)

    def _external_import(self, fi: FileIndex, name: str, scope: str) -> str | None:
        if fi.language == "javascript":
            for imp in fi.imports:
                if imp.bound == name and imp.kind != "alias" and self.js_target(fi, imp.module) is None:
                    return imp.module + (f".{imp.name}" if imp.name and imp.name not in ("default", "*") else "")
            return None
        for imp in fi.imports:
            if imp.bound == name and _visible(imp.scope, scope):
                absolute = resolve_import(imp, fi)
                if absolute and self._import_target(fi, imp) is None:
                    return absolute
        return None

    def _module_for(self, fi: FileIndex, dotted: str, scope: str):
        """Se `dotted` è un modulo importato: ("project", file) oppure ("external", nome)."""
        head, _, rest = dotted.partition(".")
        if fi.language == "javascript":
            for imp in fi.imports:
                if imp.bound == head and imp.kind == "import" and not rest:  # ns.f() / mod.f()
                    target = self.js_target(fi, imp.module)
                    return ("project", target) if target is not None else ("external", imp.module)
                if imp.bound == head and imp.kind == "from" and imp.name == "default" and not rest \
                        and self.js_target(fi, imp.module) is None:  # import fs from 'fs'
                    return ("external", imp.module)
            return None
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
            elif owner.kind == VARIABLE:
                out += self._member_of(owner, last)
        return out

    def _enclosing_class(self, fi: FileIndex, scope: str) -> Symbol | None:
        q = self._by_qual(fi)
        parts = scope.split(".") if scope else []
        for i in range(len(parts), 0, -1):
            s = q.get(".".join(parts[:i]))
            if s is not None and s.kind == CLASS:
                return s
        return None

    # -- tipi dedotti (M3.3) -------------------------------------------------------------
    # Il tipo di un valore si ricava da ciò che il codice dice: costruttori, annotazioni,
    # e da cosa restituiscono le funzioni (return X(), return self, -> X, @returns {X}),
    # anche in catena: crea().aggiungi(2).totale(), self.carrello.totale().
    def _type_of(self, fi: FileIndex, var: str, scope: str, line: int, depth: int = 0) -> list[Symbol]:
        """Le classi che una variabile contiene, se il codice lo dice."""
        if depth > _MAX_DEPTH:
            return []
        parts = scope.split(".") if scope else []
        for i in range(len(parts), -1, -1):
            sc = ".".join(parts[:i])
            hints = [a for a in fi.assigns if a.kind in ("call", "annotation") and a.scope == sc
                     and a.name == var and a.line <= line]
            if not hints:
                continue
            hint = max(hints, key=lambda a: a.line)  # l'ultima assegnazione prima della chiamata
            if hint.kind == "annotation":
                return [s for s in self._resolve_dotted(fi, hint.value, sc) if s.kind == CLASS]
            ctx = self._by_qual(fi).get(sc) if sc else None
            return self._call_result(fi, hint.value, sc, ctx, depth + 1)
        return []

    def _returns_of(self, fn: Symbol, depth: int = 0) -> list[Symbol]:
        """Le classi degli oggetti che una funzione restituisce."""
        if depth > _MAX_DEPTH:
            return []
        cached = self._ret_cache.get(fn.id)
        if cached is not None:
            return cached
        if fn.id in self._ret_busy:  # ricorsione: f restituisce f()
            return []
        self._ret_busy.add(fn.id)
        try:
            fi = self.ix.file(fn.path)
            annotated, found = [], []
            for hint in (fn.returns if fi is not None else []):
                kind, _, value = hint.partition(":")
                if kind == "ann":  # -> Carrello / @returns {Carrello}: vale più del resto
                    annotated += [s for s in self._resolve_dotted(fi, value, fn.qualname) if s.kind == CLASS]
                elif kind == "call":  # return Carrello() / return crea() / return cls()
                    found += self._call_result(fi, value, fn.qualname, fn, depth + 1)
                elif kind == "self" and fn.kind == METHOD:  # return self / return this
                    cls = self._enclosing_class(fi, fn.parent)
                    if cls is not None:
                        found.append(cls)
                elif kind == "var":  # c = Carrello(); return c
                    found += self._type_of(fi, value, fn.qualname, fn.end_line, depth + 1)
            result = _uniq(annotated or found)
        finally:
            self._ret_busy.discard(fn.id)
        self._ret_cache[fn.id] = result
        return result

    def _call_result(self, fi: FileIndex, callee: str, scope: str, ctx: Symbol | None, depth: int) -> list[Symbol]:
        """Le classi del valore prodotto da callee(...): una classe (costruttore) o ciò che la funzione restituisce."""
        if depth > _MAX_DEPTH:
            return []
        callee = callee.strip()
        if callee.startswith("new "):
            callee = callee[4:].strip()
        out: list[Symbol] = []
        for target in self._eval_callable(fi, callee, scope, ctx, depth + 1):
            if target.kind == CLASS:
                out.append(target)
            elif target.kind in (FUNCTION, METHOD):
                out += self._returns_of(target, depth + 1)
        return _uniq(out)

    def _eval_callable(self, fi: FileIndex, expr: str, scope: str, ctx: Symbol | None, depth: int) -> list[Symbol]:
        """A cosa porta l'espressione che viene chiamata: 'crea', 'Carrello.vuoto', 'crea().aggiungi'."""
        if depth > _MAX_DEPTH or not expr:
            return []
        if ctx is not None and ctx.kind == METHOD and "classmethod" in ctx.decorators \
                and ctx.params and expr == ctx.params[0]:  # cls(...) in un classmethod
            cls = self._enclosing_class(fi, ctx.qualname)
            return [cls] if cls is not None else []
        if _DOTTED.match(expr):
            got = self._resolve_dotted(fi, expr, scope)
            if got:
                return got
        base, name = _split_member(expr)
        if base is None:
            return []
        out: list[Symbol] = []
        for cls in self._instance_types(fi, base, scope, ctx, depth + 1):
            out += self._find_member(cls, name)
        return _uniq(out)

    def _instance_types(self, fi: FileIndex, expr: str, scope: str, ctx: Symbol | None, depth: int) -> list[Symbol]:
        """Le classi del valore di un'espressione: x, self, this, crea(), new X(), a.b.c, f().g()."""
        if depth > _MAX_DEPTH or not expr:
            return []
        expr = expr.strip()
        if expr == "this" and fi.language == "javascript":
            cls = self._enclosing_class(fi, scope)
            return [cls] if cls is not None else []
        if fi.language == "python" and ctx is not None and ctx.kind == METHOD and ctx.params \
                and expr == ctx.params[0] and not {"staticmethod", "classmethod"} & set(ctx.decorators):
            cls = self._enclosing_class(fi, ctx.qualname)  # self
            return [cls] if cls is not None else []
        callee = _split_call(expr)
        if callee is not None:  # qualcosa(...)
            return self._call_result(fi, callee, scope, ctx, depth + 1)
        if _IDENT.match(expr):
            return self._type_of(fi, expr, scope, 10 ** 9, depth + 1)
        base, name = _split_member(expr)
        if base is None:
            return []
        out: list[Symbol] = []
        for cls in self._instance_types(fi, base, scope, ctx, depth + 1):  # obj.attributo
            out += self._attr_types(cls, name, depth + 1)
        return _uniq(out)

    def _attr_types(self, cls: Symbol, attr: str, depth: int, seen=None) -> list[Symbol]:
        """Il tipo di un attributo: self.carrello = Carrello() / this.carrello = new Carrello()."""
        seen = seen or set()
        if depth > _MAX_DEPTH or cls.id in seen:
            return []
        seen.add(cls.id)
        fi = self.ix.file(cls.path)
        if fi is None:
            return []
        out: list[Symbol] = []
        for hint in fi.assigns:
            if hint.kind == "attr" and hint.scope == cls.qualname and hint.name == attr:
                ctx = self._by_qual(fi).get(f"{cls.qualname}.__init__") or self._by_qual(fi).get(f"{cls.qualname}.constructor")
                out += self._call_result(fi, hint.value, cls.qualname, ctx, depth + 1)
        if not out:
            for base in self.bases(cls):
                out += self._attr_types(base, attr, depth + 1, seen)
        return _uniq(out)

    def _members_of_types(self, types: list[Symbol], name: str) -> Resolution | None:
        """Il metodo `name` sulle classi possibili: certo se il tipo è uno solo, probabile se sono più."""
        got: list[Symbol] = []
        for cls in types:
            got += self._find_member(cls, name)
        got = _uniq(got)
        if not got:
            return None
        return Resolution(got, CERTAIN if len(types) == 1 else PROBABLE)

    # -- oggetti e dizionari --------------------------------------------------------
    def _member_of(self, owner: Symbol, name: str) -> list[Symbol]:
        """api.formatta / AZIONI["cve"]: il membro di un oggetto o dizionario di modulo."""
        fi = self.ix.file(owner.path)
        if fi is None:
            return []
        s = self._by_qual(fi).get(f"{owner.qualname}.{name}")
        if s is not None:
            return [s]
        for a in fi.assigns:
            if a.kind == "member" and a.scope == owner.qualname and a.name == name:
                return [t for t in self._resolve_dotted(fi, a.value, "") if t.id != owner.id]
        return []

    def _all_members(self, owner: Symbol) -> list[Symbol]:
        fi = self.ix.file(owner.path)
        if fi is None:
            return []
        out = [s for s in fi.symbols if s.parent == owner.qualname and s.kind in CALLABLE]
        for a in fi.assigns:
            if a.kind == "member" and a.scope == owner.qualname:
                out += [t for t in self._resolve_dotted(fi, a.value, "") if t.id != owner.id]
        seen, uniq = set(), []
        for s in out:
            if s.id not in seen:
                seen.add(s.id)
                uniq.append(s)
        return uniq

    # -- decoratori -------------------------------------------------------------------
    def _decorator_targets(self, sym: Symbol, deco: str) -> list[Symbol]:
        base = deco.split("(", 1)[0].strip()
        fi = self.ix.file(sym.path)
        if fi is None or not _DOTTED.match(base):
            return []
        return [t for t in self._resolve_dotted(fi, base, sym.parent) if t.kind in CALLABLE and t.id != sym.id]

    def _decorated_by_name(self) -> dict[str, list]:
        if self._decorated is None:
            self._decorated = {}
            for fi in self.ix.all_files():
                for s in fi.symbols:
                    for deco in s.decorators:
                        last = deco.split("(", 1)[0].strip().rsplit(".", 1)[-1]
                        self._decorated.setdefault(last, []).append((s, deco))
        return self._decorated

    # -- annotazioni dell'utente ---------------------------------------------------------
    def _annotation_for(self, call: Call) -> dict | None:
        if self._annotations is None:
            self._annotations = {}
            for a in getattr(self.ix, "annotations", []):
                self._annotations.setdefault((a["path"], a.get("caller", ""), a["text"]), []).append(a)
        cands = self._annotations.get((call.path, call.caller, call.text))
        if not cands:
            return None
        return min(cands, key=lambda a: abs(a["line"] - call.line))  # il codice può essersi spostato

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
            key = (call.path, call.line, call.col, call.text, call.kind)
            res = self._cache.get(key)
            if res is None:
                fi = self.ix.file(call.path)
                res = self._resolve(fi, call) if fi is not None else Resolution(label=call.text)
                ann = self._annotation_for(call) if call.kind == "call" else None
                if ann is not None:
                    target = self.ix.symbol(ann["target"])
                    if target is not None:
                        res = Resolution([target], ANNOTATED, None, annotation=ann["id"])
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
        if not name:  # getattr(obj, nome)(), f()(): si sa solo quando il programma gira
            return Resolution([], DYNAMIC, call.text)

        if recv is None:  # nome semplice: saluta(...)
            got = self._resolve_name(fi, name, scope)
            if got:
                return Resolution(got, CERTAIN)
            caller = self.caller_of(call)
            if fi.language == "python" and caller is not None and caller.kind == METHOD \
                    and "classmethod" in caller.decorators \
                    and caller.params and name == caller.params[0]:  # cls(...) in un classmethod
                cls = self._by_qual(fi).get(caller.parent)
                if cls is not None:
                    return Resolution([cls], CERTAIN)
            ext = self._external_import(fi, name, scope)
            if ext:
                return Resolution([], EXTERNAL, ext)
            if name in (JS_GLOBALS if fi.language == "javascript" else BUILTINS):
                return Resolution([], EXTERNAL, name)
            return self._probable(name, (FUNCTION, CLASS), top_level=True)

        caller = self.caller_of(call)
        q = self._by_qual(fi)
        in_method = caller is not None and caller.kind == METHOD
        if recv is None or "." not in recv:
            typed = self._type_of(fi, recv, scope, call.line) if recv and _IDENT.match(recv) else []
            res = self._members_of_types(typed, name) if typed else None
            if res is not None:  # c = Carrello() ... c.aggiungi()  /  animale: Cane ... animale.parla()
                return res
        if fi.language == "javascript" and recv in ("this", "super"):  # this.m() / super.m()
            cls = self._enclosing_class(fi, scope)
            if cls is not None:
                owners = [cls] if recv == "this" else self.bases(cls)
                for owner in owners:
                    got = self._find_member(owner, name)
                    if got:
                        return Resolution(got, CERTAIN)
            return self._probable(name, (METHOD,), label=call.text)
        if fi.language == "python" and in_method and caller.params and "staticmethod" not in caller.decorators \
                and recv == caller.params[0]:  # self.metodo() / cls.metodo()
            cls = q.get(caller.parent)
            if cls is not None and cls.kind == CLASS:
                got = self._find_member(cls, name)
                if got:
                    return Resolution(got, CERTAIN)
            return self._probable(name, (METHOD,), label=call.text)
        if fi.language == "python" and recv == "super()" and in_method:
            cls = q.get(caller.parent)
            if cls is not None:
                for base in self.bases(cls):
                    got = self._find_member(base, name)
                    if got:
                        return Resolution(got, CERTAIN)
            return Resolution([], EXTERNAL, call.text)

        if name == "[]":  # AZIONI[k](...): uno qualsiasi dei membri del dizionario/oggetto
            owners = self._resolve_dotted(fi, recv, scope) if _DOTTED.match(recv) else []
            members = [m for o in owners if o.kind == VARIABLE for m in self._all_members(o)]
            if members:
                return Resolution(members[:MAX_CANDIDATES], PROBABLE, None)
            return Resolution([], DYNAMIC, call.text)
        if recv[:1] in "\"'`[{(0123456789" or recv[:2] in ('f"', "f'", 'b"', "b'", 'r"', "r'"):
            return Resolution([], EXTERNAL, call.text)  # metodo di un letterale: "\n".join(...)
        if _DOTTED.match(recv):
            mod = self._module_for(fi, recv, scope)
            if mod is not None:  # modulo.funzione()
                if mod[0] == "external":
                    return Resolution([], EXTERNAL, f"{mod[1]}.{name}")
                got = self._resolve_name(mod[1], name, "")
                if got:
                    return Resolution(got, CERTAIN)
                return Resolution([], UNKNOWN, call.text)
            resolved_owners = self._resolve_dotted(fi, recv, scope)
            for owner in resolved_owners:
                if owner.kind == CLASS:  # Classe.metodo()
                    got = self._find_member(owner, name)
                elif owner.kind == VARIABLE:  # api.formatta() / AZIONI["cve"]()
                    got = self._member_of(owner, name)
                else:
                    got = []
                if got:
                    return Resolution(got, CERTAIN)
            head = recv.split(".")[0]
            if head in (JS_GLOBALS if fi.language == "javascript" else BUILTINS) and head not in q:  # str.join(), dict.fromkeys()...
                return Resolution([], EXTERNAL, call.text)
        # Classe(...).m(), crea().m(), self.carrello.m(), x.y.m(): tipo dedotto dal codice
        res = self._members_of_types(self._instance_types(fi, recv, scope, caller, 0), name)
        if res is not None:
            return res
        # oggetto.metodo(): il tipo dell'oggetto non è noto
        return self._probable(name, (METHOD,), label=call.text)  # oggetto.f(): solo metodi

    # -- relazioni ------------------------------------------------------------------
    # Archi visti dal nodo al centro (F), nell'ordine del flusso:
    #   prima: da cosa dipende F   -> creata_da, estende, chiama, usa
    #   dopo:  chi dipende da F    -> crea, estesa_da, chiamata_da, usata_da, importa
    def _owned(self, fi: FileIndex, focus: Symbol | None):
        """Chiamate e riferimenti che appartengono al nodo (o al codice di modulo se None)."""
        qual = focus.qualname if focus is not None else ""
        for c in [*fi.calls, *fi.refs]:
            if c.caller != qual:
                continue
            if focus is not None and not focus.contains(c.line, c.col):
                continue  # ridefinizione con lo stesso nome
            yield c

    def before(self, focus: Symbol | None, path: str) -> list[dict]:
        fi = self.ix.file(path)
        if fi is None:
            return []
        is_value = focus is not None and focus.kind in (VARIABLE, ATTRIBUTE)
        own_class = None
        if focus is not None:
            own_class = focus.parent if focus.kind == METHOD else (focus.qualname if focus.kind == CLASS else None)
        base_ids = {b.id for b in self.bases(focus)} if focus is not None and focus.kind == CLASS else set()
        owned = sorted(self._owned(fi, focus), key=lambda c: (c.line, c.col))
        first_call = next((c for c in owned if c.kind == "call"), None)
        groups: dict[str, dict] = {}
        for deco in (focus.decorators if focus is not None else []):  # @registra / @app.route("/")
            targets = self._decorator_targets(focus, deco)
            label = deco.split("(", 1)[0].strip()
            key = "|".join(t.id for t in targets) if targets else "deco:" + label
            groups[key] = {"nodes": [_brief(t) for t in targets], "label": None if targets else "@" + label,
                           "rel": "decorata_da", "confidence": CERTAIN if targets else EXTERNAL,
                           "sites": [{"path": focus.path, "line": focus.line, "col": focus.col,
                                      "end_col": focus.col, "text": "@" + deco, "caller": focus.parent}]}
        for c in owned:
            res = self.resolve(c)
            if c.kind == "ref" and res.confidence != CERTAIN:
                continue  # un riferimento conta solo se è certo: altrimenti è rumore
            targets = [t for t in res.targets if focus is None or t.id != focus.id]
            if c.kind == "ref":
                targets = [t for t in targets if not (t.kind == ATTRIBUTE and own_class and t.parent == own_class)]
            if res.targets and not targets:
                continue
            if c.kind == "call":
                rel = "creata_da" if is_value and c is first_call else "chiama"
            else:
                rel = "estende" if any(t.id in base_ids for t in targets) else "usa"
            key = "|".join(t.id for t in targets[:3]) if targets else "ext:" + (res.label or c.text)
            g = groups.get(key)
            if g is None:
                g = groups[key] = {"nodes": [_brief(t) for t in targets],
                                   "label": None if targets else (res.label or c.text),
                                   "rel": rel, "confidence": res.confidence, "sites": [],
                                   "annotation": res.annotation}
            else:
                g["rel"] = min(g["rel"], rel, key=_REL_RANK.get)
                if _RANK[res.confidence] < _RANK[g["confidence"]]:
                    g["confidence"] = res.confidence
            g["sites"].append(_site(c))
        return sorted(groups.values(), key=lambda g: (not g["nodes"], _RANK[g["confidence"]],
                                                      _REL_RANK[g["rel"]], g["sites"][0]["line"]))

    def after(self, focus: Symbol) -> list[dict]:
        accept = {focus.id}
        accept_refs = {focus.id}  # per __init__: usare il nome della classe non vuol dire costruirla
        names = {focus.name}
        if focus.kind == METHOD and focus.name in _INIT_NAMES:
            fi = self.ix.file(focus.path)
            cls = self._by_qual(fi).get(focus.parent) if fi else None
            if cls is not None:  # Classe(...) esegue Classe.__init__
                accept.add(cls.id)
                names.add(cls.name)
        for fi in self.ix.all_files():  # "from x import formatta as fmt": nel file si chiama fmt
            for imp in fi.imports:
                if imp.name in names and imp.bound != imp.name:
                    names.add(imp.bound)
        member_of_object = bool(focus.parent and (o := self.ix.symbol(f"{focus.path}::{focus.parent}"))
                                and o.kind == VARIABLE)
        for fi in self.ix.all_files():  # { cve: formatta }: si chiama con AZIONI.cve() o AZIONI[k]()
            for a in fi.assigns:
                if a.kind == "member" and a.value.rsplit(".", 1)[-1] in names:
                    names.add(a.name)
                    member_of_object = True
        if member_of_object:
            names.add("[]")
        groups: dict[str, dict] = {}
        for sym, deco in self._decorated_by_name().get(focus.name, []):  # @focus su altre funzioni
            if any(t.id in accept for t in self._decorator_targets(sym, deco)):
                site = {"path": sym.path, "line": sym.line, "col": sym.col, "end_col": sym.col,
                        "text": "@" + deco, "caller": sym.parent}
                groups.setdefault(sym.id, {"node": _brief(sym), "rel": "decora", "confidence": CERTAIN,
                                           "sites": []})["sites"].append(site)
        for name in names:
            for c in [*self.ix.calls_named(name), *self.ix.refs_named(name)]:
                res = self.resolve(c)
                if not any(t.id in (accept if c.kind == "call" else accept_refs) for t in res.targets):
                    continue
                if c.kind == "ref" and res.confidence != CERTAIN:
                    continue
                who = self.caller_of(c)
                if who is not None and who.id in accept:
                    continue  # ricorsione
                if c.kind == "call":
                    rel = "crea" if who is not None and who.kind in (VARIABLE, ATTRIBUTE) else "chiamata_da"
                elif who is not None and who.kind == CLASS and focus.kind == CLASS \
                        and any(b.id == focus.id for b in self.bases(who)):
                    rel = "estesa_da"
                else:
                    rel = "usata_da"
                self._add_after(groups, who, c, rel, res.confidence)
        for ann in getattr(self.ix, "annotations", []):  # chiamate collegate a mano dall'utente
            if ann["target"] not in accept:
                continue
            fi = self.ix.file(ann["path"])
            cands = [c for c in (fi.calls if fi else []) if c.caller == ann["caller"] and c.text == ann["text"]]
            if cands:
                c = min(cands, key=lambda c: abs(c.line - ann["line"]))
                res = self.resolve(c)
                if any(t.id in accept for t in res.targets):
                    self._add_after(groups, self.caller_of(c), c, "chiamata_da", res.confidence)
        # file che la importano senza usarla direttamente (es. un __init__.py che la ripassa)
        if not focus.parent:
            for fi in self.ix.all_files():
                for imp in fi.imports:
                    if imp.name not in names or fi.path == focus.path:
                        continue
                    if any(g["node"]["path"] == fi.path for g in groups.values()):
                        continue
                    if any(t.id in accept for t in self._follow_import(fi, imp, 0)):
                        site = {"path": fi.path, "line": imp.line, "col": imp.col,
                                "end_col": imp.col, "text": _import_text(imp)}
                        groups.setdefault(f"{fi.path}::", {"node": self.module_brief(fi.path), "rel": "importa",
                                                           "confidence": CERTAIN, "sites": []})["sites"].append(site)
        out = sorted(groups.values(), key=lambda g: (_RANK[g["confidence"]], _REL_RANK[g["rel"]],
                                                     g["node"]["path"], g["node"]["line"]))
        return out[:MAX_CALLERS]

    def _add_after(self, groups, who, c, rel, confidence) -> None:
        key = who.id if who is not None else f"{c.path}::"
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"node": _brief(who) if who is not None else self.module_brief(c.path),
                               "rel": rel, "confidence": confidence, "sites": []}
        else:
            g["rel"] = min(g["rel"], rel, key=_REL_RANK.get)
            if _RANK[confidence] < _RANK[g["confidence"]]:
                g["confidence"] = confidence
        site = _site(c)
        if not any(x["line"] == site["line"] and x["col"] == site["col"] for x in g["sites"]):
            g["sites"].append(site)

    def _imported_files(self, fi: FileIndex, imp) -> list[FileIndex]:
        if fi.language == "javascript":
            target = self.js_target(fi, imp.module) if imp.kind != "alias" else None
            return [target] if target is not None else []
        absolute = resolve_import(imp, fi)
        if not absolute:
            return []
        names = [absolute]
        if imp.kind == "from" and "." in absolute:
            names.append(absolute.rsplit(".", 1)[0])
        return [t for t in (self.module_file(n) for n in names) if t is not None]

    def importers(self, path: str) -> list[dict]:
        """I file che importano il modulo `path`."""
        target = self.ix.file(path)
        if target is None:
            return []
        out: dict[str, dict] = {}
        for fi in self.ix.all_files():
            if fi.path == path:
                continue
            for imp in fi.imports:
                if any(t is target for t in self._imported_files(fi, imp)):
                    entry = out.setdefault(fi.path, {"node": self.module_brief(fi.path), "rel": "importa",
                                                     "confidence": CERTAIN, "sites": []})
                    entry["sites"].append({"path": fi.path, "line": imp.line, "col": imp.col,
                                           "end_col": imp.col, "text": _import_text(imp)})
                    break
        return sorted(out.values(), key=lambda e: e["node"]["path"])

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
                return {"focus": self.module_brief(path), "before": self.before(None, path),
                        "after": self.importers(path)}
            return {"focus": _brief(focus), "before": self.before(focus, focus.path),
                    "after": self.after(focus)}

    def relations_at(self, path: str, line: int, col: int) -> dict:
        """Relazioni per la posizione del cursore: definizione, chiamata/riferimento o nodo corrente."""
        with self._lock:
            self._fresh()
            fi = self.ix.file(path)
            if fi is None:
                return {"indexed": False}
            # 1) il cursore è sul nome di una definizione (funzione, classe, costante...)
            for s in fi.symbols:
                if s.name_line == line and s.name_col <= col <= s.name_col + len(s.name):
                    return dict(self.relations(s, path), indexed=True, reason="definition")
            # 2) il cursore è su una chiamata o su un uso per riferimento
            hits = [c for c in [*fi.calls, *fi.refs] if c.line == line and c.col <= col <= c.end_col]
            hits.sort(key=lambda c: (c.col, c.kind == "call"), reverse=True)  # la più interna; a pari, la chiamata
            for c in hits:
                res = self.resolve(c)
                if res.targets and (c.kind == "call" or res.confidence == CERTAIN):
                    out = self.relations(res.targets[0], res.targets[0].path)
                    out.update(indexed=True, reason="call" if c.kind == "call" else "reference",
                               confidence=res.confidence, site=_site(c),
                               candidates=[_brief(t) for t in res.targets] if len(res.targets) > 1 else [])
                    return out
                if c.kind == "call":
                    return {"indexed": True, "reason": "external", "confidence": res.confidence,
                            "label": res.label or c.text, "site": _site(c)}
            # 3) il nodo che contiene il cursore (funzione, classe o costante di modulo)
            inside = [s for s in fi.symbols if s.contains(line, col)
                      and (s.kind in SCOPE_KINDS or not s.parent)]
            if inside:
                node = max(inside, key=lambda s: (s.line, s.col))
                return dict(self.relations(node, path), indexed=True, reason="scope")
            return dict(self.relations(None, path), indexed=True, reason="module")

def _uniq(symbols: list[Symbol]) -> list[Symbol]:
    seen, out = set(), []
    for s in symbols:
        if s.id not in seen:
            seen.add(s.id)
            out.append(s)
    return out


def _split_call(expr: str) -> str | None:
    """'crea(1, (2))' -> 'crea'; 'new X()' -> 'new X'; None se non finisce con una chiamata."""
    if not expr.endswith(")"):
        return None
    depth, quote = 0, None
    for i in range(len(expr) - 1, -1, -1):
        ch = expr[i]
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in "\"'`":
            quote = ch
        elif ch in ")]}":
            depth += 1
        elif ch in "([{":
            depth -= 1
            if depth == 0:
                callee = expr[:i].strip()
                return callee or None
    return None


def _split_member(expr: str) -> tuple[str | None, str | None]:
    """'a.b(c).d' -> ('a.b(c)', 'd'): l'ultimo accesso a membro fuori da parentesi e stringhe."""
    depth, quote = 0, None
    for i in range(len(expr) - 1, -1, -1):
        ch = expr[i]
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in "\"'`":
            quote = ch
        elif ch in ")]}":
            depth += 1
        elif ch in "([{":
            depth -= 1
        elif ch == "." and depth == 0:
            name = expr[i + 1:].strip()
            base = expr[:i].strip()
            if base and _IDENT.match(name):
                return base, name
            return None, None
    return None, None


def _site(call: Call) -> dict:
    return {"path": call.path, "line": call.line, "col": call.col, "end_col": call.end_col,
            "text": call.text, "caller": call.caller}


def _import_text(imp) -> str:
    if imp.kind == "import":
        return f"import {imp.module}" + (f" as {imp.bound}" if imp.bound != imp.module.split(".")[0] else "")
    alias = f" as {imp.bound}" if imp.name and imp.bound != imp.name else ""
    return f"from {imp.module} import {imp.name}{alias}"
