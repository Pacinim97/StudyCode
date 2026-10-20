"""Vista di flusso (M3.5): la sequenza dei passi a partire da un punto di ingresso.

L'albero delle cartelle mostra come è *organizzato* il codice (vista di sviluppo);
qui si vede come *funziona* (vista di processo): da un punto di ingresso si seguono le
chiamate nell'ordine in cui vengono eseguite e ogni passo finisce nella corsia del suo
pacchetto o modulo. È un ordine statico, letto dal codice: i passi dentro if, cicli,
try/except e funzioni anonime sono segnati, perché non è detto che vengano eseguiti
(o che vengano eseguiti una volta sola).
"""
from __future__ import annotations

import importlib
import posixpath

from .index import _brief
from .model import CLASS, FUNCTION, METHOD, VARIABLE, Call, Symbol
from .resolver import ANNOTATED, CERTAIN, DYNAMIC, PROBABLE, Resolver

MAX_STEPS = 600
MAX_DEPTH = 12
DEFAULT_DEPTH = 3
MAX_ENTRIES = 80
MAIN_NAMES = {"main", "run", "cli", "start", "avvia", "app", "execute", "esegui_tutto"}
MAIN_FILES = {"__main__.py", "main.py", "cli.py", "app.py", "index.js", "main.js", "app.js", "server.js", "cli.js"}

_CALL_TYPES = {"call", "call_expression", "new_expression"}
_FUNC_TYPES = {"function_definition", "lambda", "function_declaration", "function_expression", "function",
               "arrow_function", "method_definition", "generator_function", "generator_function_declaration"}
_STOP_TYPES = {"class_definition", "class_declaration", "class_body", "module", "program"}
_LOOP_TYPES = {"for_statement", "while_statement", "for_in_statement", "do_statement", "list_comprehension",
               "set_comprehension", "dictionary_comprehension", "generator_expression"}
_LANG_MODULES = {"python": "studycode.core.parsers.python", "javascript": "studycode.core.parsers.javascript"}


# ---------------------------------------------------------------------------------------
# Contesto di ogni chiamata (rileggendo il file con tree-sitter): ordine e rami
# ---------------------------------------------------------------------------------------
class _Source:
    """Albero sintattico di un file, per sapere dove sta ogni chiamata."""

    def __init__(self, text: str, language: str) -> None:
        self.ok = False
        self.lines = text.encode("utf-8").split(b"\n")
        mod = _LANG_MODULES.get(language)
        if not mod:
            return
        try:
            import tree_sitter as ts
            lang = importlib.import_module(mod)._LANGUAGE
            self.tree = ts.Parser(lang).parse(text.encode("utf-8"))
            self.ok = True
        except Exception:  # noqa: BLE001 - senza albero si usa l'ordine di riga
            self.ok = False

    def point(self, line: int, col: int) -> tuple[int, int]:
        """Riga/colonna dell'editor (UTF-16, da 1) -> punto tree-sitter (riga da 0, byte)."""
        row = line - 1
        raw = self.lines[row] if 0 <= row < len(self.lines) else b""
        if raw.isascii():
            return row, max(0, col - 1)
        units, out = 0, 0
        for ch in raw.decode("utf-8", "replace"):
            if units >= col - 1:
                break
            units += 2 if ord(ch) > 0xFFFF else 1
            out += len(ch.encode("utf-8"))
        return row, out

    def node_of(self, call: Call):
        if not self.ok:
            return None
        pt = self.point(call.line, call.col)
        node = self.tree.root_node.descendant_for_point_range(pt, pt)
        if call.kind == "ref":
            return node
        end = self.point(call.line, call.end_col)
        found, n = [], node
        while n is not None:  # le chiamate che cominciano qui: a.b().c() ne ha due
            if n.type in _CALL_TYPES:
                callee = _callee(n)
                if n.start_point == pt or (callee is not None and callee.start_point == pt):
                    if callee is not None and callee.end_point == end:
                        return n
                    found.append(n)
                elif n.start_point < pt:
                    break
            n = n.parent
        if found:
            return found[0]
        return node


def _callee(node):
    return node.child_by_field_name("function") or node.child_by_field_name("constructor")


def _same(a, b) -> bool:
    return a is not None and b is not None and a.start_byte == b.start_byte and a.end_byte == b.end_byte


def _is_self_definition(node, owner: Symbol | None) -> bool:
    """La funzione anonima che incontriamo è il chiamante stesso (const f = () => {...})?"""
    if owner is None:
        return False
    parent = node.parent
    if parent is not None:
        name = parent.child_by_field_name("name") or parent.child_by_field_name("left") or parent.child_by_field_name("key")
        if name is not None and name.text.decode("utf-8", "replace").split(".")[-1] == owner.name:
            return True
    r, _ = node.start_point
    return r + 1 == owner.line or r + 1 == owner.name_line


def contexts(node, owner: Symbol | None) -> list[str]:
    """Dove sta la chiamata dentro il suo chiamante: if / loop / try / except / callback."""
    out: list[str] = []
    child, n = node, node.parent if node is not None else None
    while n is not None:
        t = n.type
        if t in _FUNC_TYPES:
            if t in ("function_definition", "function_declaration", "method_definition",
                     "generator_function_declaration") or _is_self_definition(n, owner):
                break
            out.append("callback")  # funzione anonima: eseguita quando (e se) qualcuno la richiama
        elif t in _STOP_TYPES:
            break
        elif t in ("if_statement", "elif_clause"):
            if t == "elif_clause" or not _same(n.child_by_field_name("condition"), child):
                out.append("if")
        elif t in ("case_clause", "switch_case", "switch_default", "else_clause"):
            out.append("if")
        elif t == "conditional_expression":  # a if cond else b
            named = [c for c in n.named_children]
            if not (len(named) == 3 and _same(named[1], child)):
                out.append("if")
        elif t == "ternary_expression":
            if not _same(n.child_by_field_name("condition"), child):
                out.append("if")
        elif t in ("boolean_operator", "binary_expression"):
            op = n.child_by_field_name("operator")
            op_text = op.text.decode() if op is not None else ""
            if op_text in ("and", "or", "&&", "||", "??") and _same(n.child_by_field_name("right"), child):
                out.append("if")
        elif t in _LOOP_TYPES:
            once = n.child_by_field_name("right") if t in ("for_statement", "for_in_statement") else None
            if t == "for_statement" and once is None:
                once = n.child_by_field_name("initializer")
            if not _same(once, child):
                out.append("loop")
        elif t == "try_statement":
            out.append("try")
        elif t in ("except_clause", "catch_clause"):
            out.append("except")
            child, n = n, n.parent  # salta il try che lo contiene
        elif t in ("finally_clause",):
            child, n = n, n.parent
        child, n = n, n.parent if n is not None else None
    seen: list[str] = []
    for c in out:
        if c not in seen:
            seen.append(c)
    return seen


# ---------------------------------------------------------------------------------------
# Punti di ingresso e percorso
# ---------------------------------------------------------------------------------------
class Flow:
    def __init__(self, resolver: Resolver, read_text=None) -> None:
        self.r = resolver
        self.ix = resolver.ix
        self._read = read_text  # path -> testo, per rileggere l'albero dei file
        self._sources: dict[str, _Source | None] = {}
        self._calls: dict[str, dict[str, list[Call]]] = {}
        self._makers: dict[str, dict | None] = {}

    # -- appoggi ----------------------------------------------------------------------
    def _source(self, path: str) -> _Source | None:
        if path not in self._sources:
            fi = self.ix.file(path)
            text = self._read(path) if (self._read and fi) else None
            self._sources[path] = _Source(text, fi.language) if text is not None else None
        return self._sources[path]

    def _by_caller(self, path: str) -> dict[str, list[Call]]:
        if path not in self._calls:
            groups: dict[str, list[Call]] = {}
            fi = self.ix.file(path)
            if fi is not None:
                for c in list(fi.calls) + list(fi.refs):
                    groups.setdefault(c.caller, []).append(c)
            self._calls[path] = groups
        return self._calls[path]

    def _ordered(self, path: str, callers: list[str], owner: Symbol | None) -> list[tuple[Call, list[str]]]:
        """Le chiamate di un chiamante nell'ordine di esecuzione: prima gli argomenti, poi la
        chiamata che li usa (decodifica(scarica(url)) -> scarica, poi decodifica)."""
        src = self._source(path)
        rows = []
        groups = self._by_caller(path)
        for caller in callers:
            for c in groups.get(caller, []):
                node = src.node_of(c) if src else None
                if node is not None:
                    key = (node.end_point[0], node.end_point[1], c.kind == "call")
                    ctx = contexts(node, owner)
                else:
                    key = (c.line - 1, c.col, c.kind == "call")
                    ctx = []
                rows.append((key, c, ctx))
        rows.sort(key=lambda r: r[0])
        return [(c, ctx) for _, c, ctx in rows]

    def _body(self, sym: Symbol) -> Symbol | None:
        """Dove continua il flusso quando si arriva a sym: la funzione stessa, il costruttore di una classe."""
        if sym.kind in (FUNCTION, METHOD):
            return sym
        if sym.kind == CLASS:
            for name in ("__init__", "constructor"):
                found = self.r._find_member(sym, name)
                if found:
                    return found[0]
        return None

    def _made_by(self, sym: Symbol) -> dict | None:
        """Costante creata da una funzione del progetto (const formattaCVE = creaFormatter('CVE')):
        è un nodo ponte del flusso. Le costanti create da librerie (logger, TypeVar) no."""
        if sym.id not in self._makers:
            fi = self.ix.file(sym.path)
            made = None
            if fi and any(a.kind == "call" and a.name == sym.name and a.scope == sym.parent for a in fi.assigns):
                made = next((g["nodes"][0] for g in self.r.before(sym, sym.path)
                             if g["rel"] == "creata_da" and g["nodes"]), None)
            self._makers[sym.id] = made
        return self._makers[sym.id]

    def _project_targets(self, call: Call):
        res = self.r.resolve(call)
        targets = res.targets
        if call.kind == "ref":
            # funzioni passate come valore (map(f, ...), callback) e costanti create da una fabbrica;
            # una classe usata come tipo (isinstance(x, C)) non è un passo del flusso
            targets = [t for t in targets if t.kind in (FUNCTION, METHOD)
                       or (t.kind == VARIABLE and self._made_by(t) is not None)]
        return res, targets

    # -- punti di ingresso --------------------------------------------------------------
    def entries(self) -> list[dict]:
        called: set[str] = set()
        out_calls: dict[str, int] = {}
        module_calls: dict[str, int] = {}
        for fi in self.ix.all_files():
            for c in list(fi.calls) + list(fi.refs):
                _, targets = self._project_targets(c)
                if not targets:
                    continue
                for t in targets if c.caller else []:  # if __name__ == "__main__": main() non conta
                    called.add(t.id)
                    body = self._body(t)
                    if body is not None:
                        called.add(body.id)
                key = f"{fi.path}::{c.caller}"
                out_calls[key] = out_calls.get(key, 0) + 1
                if not c.caller:
                    module_calls[fi.path] = module_calls.get(fi.path, 0) + 1
        found = []
        for fi in self.ix.all_files():
            for s in fi.symbols:
                if s.kind not in (FUNCTION, METHOD):
                    continue
                n = out_calls.get(s.id, 0)
                if s.id in called or not n:
                    continue  # chiamata da qualcun altro: non è un inizio
                rank = 0 if s.name in MAIN_NAMES else 2
                found.append((rank, -n, s.path, s.line, _entry(_brief(s), n, "main" if rank == 0 else "root")))
            n = module_calls.get(fi.path, 0)
            if n:
                base = posixpath.basename(fi.path)
                rank = 1 if base in MAIN_FILES else 3
                found.append((rank, -n, fi.path, 0, _entry(self.r.module_brief(fi.path), n, "script")))
        found.sort(key=lambda r: r[:4])
        return [r[4] for r in found[:MAX_ENTRIES]]

    # -- percorso -----------------------------------------------------------------------
    def trace(self, start: Symbol | None, path: str, group: str = "package",
              depth: int = DEFAULT_DEPTH, probable: bool = False) -> dict:
        max_depth = max(1, min(int(depth), MAX_DEPTH))
        hidden = 0
        lane_of = (lambda p: posixpath.dirname(p)) if group == "package" else (lambda p: p)
        steps: list[dict] = []
        expanded: set[str] = set()
        truncated = False

        if start is None:
            fi = self.ix.file(path)
            callers = [""] + ([s.qualname for s in fi.symbols if s.kind == VARIABLE and not s.parent] if fi else [])
            entry_node, entry_id = self.r.module_brief(path), f"{path}::"
        else:
            start = self._body(start) or start
            callers = [start.qualname]
            entry_node, entry_id = _brief(start), start.id
        steps.append(_step(entry_node, lane_of(path if start is None else start.path), 0, None, [], "certain"))
        expanded.add(entry_id)

        def visit(fpath: str, qualnames: list[str], owner: Symbol | None, depth: int, stack: frozenset) -> None:
            nonlocal truncated, hidden
            for call, ctx in self._ordered(fpath, qualnames, owner):
                if len(steps) >= MAX_STEPS:
                    truncated = True
                    return
                res, targets = self._project_targets(call)
                if not targets:
                    if res.confidence == DYNAMIC and call.kind == "call":
                        steps.append(_step(None, lane_of(fpath), depth, call, ctx, DYNAMIC, label=res.label or call.text))
                    continue
                sure = res.confidence in (CERTAIN, ANNOTATED)
                if not sure and not (probable and res.confidence == PROBABLE):
                    hidden += 1
                    continue
                tgt = targets[0]
                st = _step(_brief(tgt), lane_of(tgt.path), depth, call, ctx, res.confidence)
                st["alternatives"] = [_brief(t) for t in targets[1:6]]
                if call.kind == "ref":
                    st["use"] = True
                if tgt.kind == VARIABLE:  # formattaCVE: chi l'ha creata (nodo ponte)
                    st["made_by"] = self._made_by(tgt)
                body = self._body(tgt)
                if body is not None:
                    if body.id in stack:
                        st["recursive"] = True
                    elif body.id in expanded:
                        st["repeat"] = True
                prev = steps[-1]
                if (body is None or st.get("repeat") or st.get("recursive")) and prev.get("node") \
                        and prev["node"]["id"] == tgt.id and prev["depth"] == depth and prev["ctx"] == ctx \
                        and prev.get("use") == st.get("use") and prev["site"] and prev["site"]["caller"] == call.caller:
                    prev["times"] = prev.get("times", 1) + 1  # f(); f(); f() -> un passo ×3
                    continue
                steps.append(st)
                if body is None or st.get("repeat") or st.get("recursive"):
                    continue
                if not sure:
                    continue  # probabile: si mostra ma non si scende
                if depth >= max_depth:
                    st["more"] = bool(self._has_steps(body))
                else:
                    expanded.add(body.id)
                    visit(body.path, [body.qualname], body, depth + 1, stack | {body.id})

        visit(path if start is None else start.path, callers, start, 1, frozenset({entry_id}))

        lanes: list[dict] = []
        index: dict[str, int] = {}
        for st in steps:
            if st["lane"] not in index:
                index[st["lane"]] = len(lanes)
                lanes.append({"id": st["lane"], "count": 0})
            lanes[index[st["lane"]]]["count"] += 1
            st["lane_index"] = index[st["lane"]]
        moves: dict[tuple[str, str], int] = {}
        for a, b in zip(steps, steps[1:]):
            if a["lane"] != b["lane"]:
                moves[(a["lane"], b["lane"])] = moves.get((a["lane"], b["lane"]), 0) + 1
        transitions = [{"from": a, "to": b, "count": n}
                       for (a, b), n in sorted(moves.items(), key=lambda kv: (-kv[1], kv[0]))]
        return {"entry": entry_node, "group": group, "depth": max_depth, "probable": probable,
                "steps": steps, "lanes": lanes, "transitions": transitions,
                "truncated": truncated, "hidden": hidden}

    def _has_steps(self, body: Symbol) -> bool:
        for c in self._by_caller(body.path).get(body.qualname, []):
            res, targets = self._project_targets(c)
            if targets and res.confidence in (CERTAIN, ANNOTATED):
                return True
        return False


def _entry(node: dict, calls: int, why: str) -> dict:
    return {"node": node, "calls": calls, "why": why}


def _step(node, lane: str, depth: int, call: Call | None, ctx: list[str], confidence: str, label=None) -> dict:
    return {"node": node, "label": label, "lane": lane, "depth": depth, "ctx": ctx,
            "confidence": confidence,
            "site": None if call is None else {"path": call.path, "line": call.line, "col": call.col,
                                               "end_col": call.end_col, "text": call.text, "caller": call.caller}}
