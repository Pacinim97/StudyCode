"""Parser JavaScript (.js .mjs .cjs .jsx): simboli, import/export, chiamate e riferimenti.

Stesso modello del parser Python, così indice, risolutore e pannello funzionano uguali:
- nodi: function, class e metodi; const/let/var di modulo (una arrow function o una
  function expression assegnata è una funzione); exports.x = ... e export default;
- import ES (`import {a as b} from './m.js'`, `import * as ns`, `import x from`) e
  CommonJS (`const x = require('./m')`, `const {a} = require('./m')`); re-export
  (`export {x} from './m'`, `export * from`) e alias (`export {a as b}`, `export default a`);
- chiamate (`f()`, `obj.m()`, `new Classe()`, `this.m()`) e riferimenti (una funzione
  passata come argomento: `lista.map(formattaCVE)`), esclusi i nomi locali.

Gli import vengono risolti più avanti, per percorso relativo (vedi resolver.js_target).
"""
from __future__ import annotations

import re
from collections import defaultdict

import tree_sitter as ts
import tree_sitter_javascript as tsjs

from ..model import ATTRIBUTE, CLASS, FUNCTION, METHOD, VARIABLE, Assign, Call, FileIndex, Import, Symbol
from .base import LineMap, count_errors, one_line, text_of

_LANGUAGE = ts.Language(tsjs.language())

_DOTTED = re.compile(r"[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*)*")
_FUNC_VALUES = {"arrow_function", "function_expression", "generator_function", "function"}
_CLASS_VALUES = {"class"}
_DECLS = {"lexical_declaration", "variable_declaration"}
_PATTERNS = {"object_pattern", "array_pattern", "rest_pattern", "assignment_pattern",
             "pair_pattern", "shorthand_property_identifier_pattern"}

# globali dell'ambiente (browser/Node): mai nodi del progetto
JS_GLOBALS = frozenset("""
console Math JSON Object Array Promise String Number Boolean Date Error TypeError RangeError
Map Set WeakMap WeakSet Symbol RegExp BigInt Intl Reflect Proxy parseInt parseFloat isNaN isFinite
setTimeout setInterval clearTimeout clearInterval setImmediate queueMicrotask structuredClone
require module exports process Buffer global globalThis window document navigator location fetch
undefined NaN Infinity arguments encodeURIComponent decodeURIComponent encodeURI decodeURI
eval Function atob btoa escape unescape XMLHttpRequest WebSocket EventSource Worker
""".split())


class _Scope:
    __slots__ = ("qualname", "kind", "class_qualname")

    def __init__(self, qualname="", kind="module", class_qualname=None):
        self.qualname = qualname
        self.kind = kind                    # module | class | function | variable
        self.class_qualname = class_qualname  # per i metodi: la classe (this.x)


class JavaScriptParser:
    language = "javascript"

    def __init__(self) -> None:
        self._parser = ts.Parser(_LANGUAGE)

    def parse(self, text: str, path: str) -> FileIndex:
        source = text.encode("utf-8")
        tree = self._parser.parse(source)
        root = tree.root_node
        w = _Walker(path, LineMap(source))
        w.run(root)
        fi = FileIndex(path=path, language=self.language, module=None)
        fi.symbols = sorted(w.symbols, key=lambda s: (s.line, s.col))
        fi.imports = w.imports
        fi.calls = w.calls
        fi.refs = w.finish_refs()
        fi.assigns = w.assigns
        fi.errors = count_errors(root)
        fi.lines = w.lines.line_count
        return fi


def _string_value(node) -> str | None:
    if node is None or node.type != "string":
        return None
    return "".join(text_of(c) for c in node.named_children if c.type == "string_fragment")


def _jsdoc(node) -> str | None:
    """Prima riga del commento /** ... */ subito prima della dichiarazione."""
    target = node.parent if node.parent is not None and node.parent.type == "export_statement" else node
    prev = target.prev_named_sibling
    if prev is None or prev.type != "comment":
        return None
    text = text_of(prev)
    if not text.startswith("/**"):
        return None
    for line in text[3:-2].splitlines():
        line = line.strip().lstrip("*").strip()
        if line and not line.startswith("@"):
            return one_line(line, 200)
    return None


class _Walker:
    def __init__(self, path: str, lines: LineMap) -> None:
        self.path = path
        self.lines = lines
        self.symbols: list[Symbol] = []
        self.imports: list[Import] = []
        self.calls: list[Call] = []
        self.assigns: list[Assign] = []
        self._refs: list[Call] = []
        self._ids: set[str] = set()
        self._seen: set[tuple[str, str]] = set()
        self._locals: dict[str, set[str]] = defaultdict(set)
        self._func_scopes: set[str] = set()
        self._sym_by_qual: dict[str, Symbol] = {}

    def run(self, root) -> None:
        stack = [(root, _Scope())]
        while stack:
            node, scope = stack.pop()
            for child, child_scope in reversed(self._visit(node, scope)):
                stack.append((child, child_scope))

    # -- smistamento -------------------------------------------------------------
    def _visit(self, node, scope: _Scope) -> list:
        t = node.type
        if t == "comment":
            return []
        if t == "import_statement":
            self._import(node, scope)
            return []
        if t == "export_statement":
            return self._export(node, scope)
        if t in ("function_declaration", "generator_function_declaration"):
            return self._function(node, node.child_by_field_name("name"), scope)
        if t in ("class_declaration", "class"):
            return self._class(node, node.child_by_field_name("name"), scope)
        if t in _DECLS:
            return self._declaration(node, scope)
        if t == "identifier":
            if not _is_binding(node):
                self._ref(node, text_of(node), None, scope)
            return []
        if t == "shorthand_property_identifier":  # { a, b } in un oggetto: usa a e b
            self._ref(node, text_of(node), None, scope)
            return []
        if t == "member_expression":
            self._member(node, scope)
        elif t == "call_expression":
            self._call(node, node.child_by_field_name("function"), scope)
        elif t == "new_expression":
            self._call(node, node.child_by_field_name("constructor"), scope)
        elif t == "assignment_expression":
            special = self._assignment(node, scope)
            if special is not None:
                return special
        elif t in _FUNC_VALUES:  # callback anonima: i parametri sono locali di chi la contiene
            self._bind(node.child_by_field_name("parameters") or node.child_by_field_name("parameter"), scope)
        elif t == "return_statement" and scope.kind == "function" and node.named_children:
            sym = self._sym_by_qual.get(scope.qualname)
            hint = _value_hint(node.named_children[0])
            if sym is not None and hint and hint not in sym.returns:
                sym.returns.append(hint)
        elif t == "catch_clause":
            self._bind(node.child_by_field_name("parameter"), scope)
        elif t in ("for_in_statement",):
            self._bind(node.child_by_field_name("left"), scope)
        return [(c, scope) for c in node.named_children]

    # -- definizioni ---------------------------------------------------------------
    def _add(self, node, name_node, name, kind, scope: _Scope, **extra) -> Symbol:
        qualname = f"{scope.qualname}.{name}" if scope.qualname else name
        sid = f"{self.path}::{qualname}"
        if sid in self._ids:
            sid = f"{sid}@{node.start_point[0] + 1}"
        self._ids.add(sid)
        line, col = self.lines.start(node)
        end_line, end_col = self.lines.end(node)
        name_line, name_col = self.lines.start(name_node)
        sym = Symbol(id=sid, name=name, qualname=qualname, kind=kind, path=self.path,
                     line=line, col=col, end_line=end_line, end_col=end_col,
                     name_line=name_line, name_col=name_col, parent=scope.qualname, **extra)
        self.symbols.append(sym)
        self._sym_by_qual[qualname] = sym
        return sym

    def _function(self, node, name_node, scope: _Scope, name: str | None = None,
                  span=None, kind: str | None = None) -> list:
        """function f(){}, const f = () => {}, metodi: crea il nodo e analizza il corpo dentro di esso."""
        if name_node is None and name is None:
            return [(c, scope) for c in node.named_children]
        name = name or text_of(name_node)
        params_node = node.child_by_field_name("parameters") or node.child_by_field_name("parameter")
        params = _param_names(params_node)
        if kind is None:
            kind = METHOD if scope.kind == "class" else FUNCTION
        is_async = any(c.type == "async" for c in node.children)
        prefix = "async " if is_async else ""
        if node.type == "arrow_function":
            sig = f"{prefix}{name} = ({', '.join(params)}) =>"
        elif kind == METHOD:
            sig = f"{prefix}{name}({', '.join(params)})"
        else:
            sig = f"{prefix}function {name}({', '.join(params)})"
        sym = self._add(span or node, name_node or node, name, kind, scope, signature=one_line(sig, 200),
                        doc=_jsdoc(span or node), params=params, is_async=is_async)
        ann = _jsdoc_returns(span or node)
        if ann:
            sym.returns.append("ann:" + ann)
        body_node = node.child_by_field_name("body")
        if node.type == "arrow_function" and body_node is not None and body_node.type != "statement_block":
            hint = _value_hint(body_node)  # () => new Ordine()
            if hint:
                sym.returns.append(hint)
        inner = _Scope(sym.qualname, "function",
                       scope.qualname if kind == METHOD else scope.class_qualname)
        self._func_scopes.add(sym.qualname)
        self._bind(params_node, inner)
        kids = []
        if params_node is not None:
            kids.append((params_node, inner))  # valori predefiniti: appartengono alla funzione
        body = node.child_by_field_name("body")
        if body is not None:
            kids.append((body, inner))
        return kids

    def _class(self, node, name_node, scope: _Scope, name: str | None = None, span=None) -> list:
        if name_node is None and name is None:
            return [(c, scope) for c in node.named_children]
        name = name or text_of(name_node)
        heritage = next((c for c in node.named_children if c.type == "class_heritage"), None)
        bases = [one_line(text_of(b), 120) for b in heritage.named_children] if heritage is not None else []
        sym = self._add(span or node, name_node or node, name, CLASS, scope,
                        signature=f"class {name}" + (f" extends {', '.join(bases)}" if bases else ""),
                        doc=_jsdoc(span or node), bases=bases)
        inner = _Scope(sym.qualname, "class")
        kids = []
        if heritage is not None:
            kids.append((heritage, inner))  # la classe "usa" la sua base
        body = node.child_by_field_name("body")
        if body is None:
            return kids
        for member in body.named_children:
            if member.type == "method_definition":
                mname = member.child_by_field_name("name")
                kids += self._function(member, mname, inner, kind=METHOD)
            elif member.type in ("field_definition", "public_field_definition"):
                prop = member.child_by_field_name("property") or member.child_by_field_name("name")
                value = member.child_by_field_name("value")
                if prop is None:
                    continue
                if value is not None and value.type in _FUNC_VALUES:
                    kids += self._function(value, prop, inner, name=text_of(prop), span=member, kind=METHOD)
                else:
                    self._add(member, prop, text_of(prop), ATTRIBUTE, inner,
                              signature=one_line(text_of(member), 160))
                    if value is not None:
                        kids.append((value, inner))
            else:
                kids.append((member, inner))
        return kids

    def _declaration(self, node, scope: _Scope) -> list:
        kids = []
        for decl in node.named_children:
            if decl.type != "variable_declarator":
                kids.append((decl, scope))
                continue
            name_node = decl.child_by_field_name("name")
            value = decl.child_by_field_name("value")
            if name_node is None:
                continue
            # const x = require('./m')  /  const {a, b: c} = require('./m')
            spec = _require_spec(value)
            if spec is not None:
                self._require(decl, name_node, spec, scope)
                continue
            if name_node.type != "identifier":  # destrutturazione: nomi locali o di modulo
                if scope.kind in ("function", "variable"):
                    self._bind(name_node, scope)
                kids.append((name_node, scope))
                if value is not None:
                    kids.append((value, scope))
                continue
            name = text_of(name_node)
            span = node if len(node.named_children) == 1 else decl
            if value is not None and value.type in _FUNC_VALUES:
                if scope.kind == "function":
                    self._locals[scope.qualname].add(name)
                kids += self._function(value, name_node, scope if scope.kind != "variable" else _Scope(),
                                       name=name, span=span, kind=FUNCTION)
                continue
            if value is not None and value.type in _CLASS_VALUES:
                kids += self._class(value, name_node, scope, name=name, span=span)
                continue
            self._hint(decl, name, value, scope)
            if scope.kind in ("module", "class"):
                if (scope.qualname, name) not in self._seen:
                    self._seen.add((scope.qualname, name))
                    self._add(span, name_node, name, VARIABLE if scope.kind == "module" else ATTRIBUTE, scope,
                              signature=one_line(text_of(span), 160), doc=_jsdoc(span))
                var_scope = _Scope(f"{scope.qualname}.{name}" if scope.qualname else name, "variable")
                if value is not None and value.type == "object" and scope.kind == "module":
                    kids += self._object_members(value, var_scope)  # const api = { f, g: () => ... }
                elif value is not None:
                    kids.append((value, var_scope))  # ciò che sta a destra appartiene a x
            else:
                self._locals[scope.qualname].add(name)
                if value is not None:
                    kids.append((value, scope))
        return kids

    def _object_members(self, obj, scope: _Scope) -> list:
        """Le proprietà di un oggetto di modulo diventano membri del nodo: api.formatta() -> formatta."""
        kids = []
        for m in obj.named_children:
            if m.type == "shorthand_property_identifier":  # { formatta }
                n = text_of(m)
                self.assigns.append(Assign(self.path, m.start_point[0] + 1, scope.qualname, n, n, "member"))
                kids.append((m, scope))
            elif m.type == "pair":
                key = m.child_by_field_name("key")
                value = m.child_by_field_name("value")
                kname = _ident_text(key) if key is not None and key.type in ("property_identifier", "string") else None
                if kname is None or value is None:
                    kids.append((m, scope))
                elif value.type in _FUNC_VALUES:  # maiuscolo: (x) => ...
                    kids += self._function(value, key, scope, name=kname, span=m, kind=FUNCTION)
                else:
                    if value.type in ("identifier", "member_expression") and _DOTTED.fullmatch(text_of(value)):
                        self.assigns.append(Assign(self.path, m.start_point[0] + 1, scope.qualname, kname,
                                                   text_of(value), "member"))
                    kids.append((value, scope))
            elif m.type == "method_definition":  # log(msg) { ... }
                kids += self._function(m, m.child_by_field_name("name"), scope, kind=FUNCTION)
            else:
                kids.append((m, scope))
        return kids

    def _hint(self, decl, name: str, value, scope: _Scope) -> None:
        """const c = new Carrello() / const c = Carrello.crea(): indizio sul tipo di c."""
        if value is None:
            return
        hint = _value_hint(value)
        if hint and hint.startswith("call:"):  # const c = new Carrello() / crea() / new Carrello().aggiungi(1)
            self.assigns.append(Assign(self.path, decl.start_point[0] + 1, scope.qualname, name,
                                       hint[5:], "call"))

    def _assignment(self, node, scope: _Scope):
        """exports.x = ..., module.exports = ..., this.x = ... nel costruttore."""
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        if left is None or right is None:
            return None
        ltext = text_of(left)
        export_name = None
        if left.type == "member_expression" and re.fullmatch(r"(module\.)?exports\.[A-Za-z_$][\w$]*", ltext):
            export_name = ltext.rsplit(".", 1)[1]
        elif ltext == "module.exports":
            if right.type == "identifier":
                self.imports.append(self._mk_import(node, "alias", "", text_of(right), "default", scope))
                return [(right, scope)]
            if right.type in _FUNC_VALUES or right.type in _CLASS_VALUES:
                export_name = "default"
            else:
                return None  # module.exports = { a, b }: i riferimenti li registra la visita normale
        if export_name is not None and scope.kind == "module":
            prop = left.child_by_field_name("property") if left.type == "member_expression" else left
            span = node.parent if node.parent is not None and node.parent.type == "expression_statement" else node
            if right.type in _FUNC_VALUES:
                return self._function(right, prop, scope, name=export_name, span=span, kind=FUNCTION)
            if right.type in _CLASS_VALUES:
                return self._class(right, prop, scope, name=export_name, span=span)
            if (scope.qualname, export_name) not in self._seen:
                self._seen.add((scope.qualname, export_name))
                self._add(span, prop, export_name, VARIABLE, scope, signature=one_line(text_of(span), 160))
            return [(right, _Scope(export_name, "variable"))]
        # this.x = ... dentro un metodo: attributo della classe
        if left.type == "member_expression" and scope.class_qualname:
            obj = left.child_by_field_name("object")
            prop = left.child_by_field_name("property")
            if obj is not None and obj.type == "this" and prop is not None:
                key = (scope.class_qualname, text_of(prop))
                if key not in self._seen:
                    self._seen.add(key)
                    span = node.parent if node.parent is not None else node
                    self._add(span, prop, text_of(prop), ATTRIBUTE, _Scope(scope.class_qualname, "class"),
                              signature=one_line(text_of(span), 160))
                hint = _value_hint(right)
                if hint and hint.startswith("call:"):  # this.carrello = new Carrello()
                    self.assigns.append(Assign(self.path, node.start_point[0] + 1, scope.class_qualname,
                                               text_of(prop), hint[5:], "attr"))
                return [(right, scope)]
        if left.type == "identifier" and scope.kind in ("function", "variable"):
            return [(right, scope)]  # assegnare a una variabile non è "usarla"
        return None

    # -- import / export -----------------------------------------------------------
    def _mk_import(self, node, kind, module, name, bound, scope: _Scope) -> Import:
        line, col = self.lines.start(node)
        return Import(self.path, line, col, kind, module, name, bound, scope.qualname)

    def _import(self, node, scope: _Scope) -> None:
        spec = _string_value(node.child_by_field_name("source"))
        if spec is None:
            return
        clause = next((c for c in node.named_children if c.type == "import_clause"), None)
        if clause is None:  # import './side-effect.js'
            return
        for part in clause.named_children:
            if part.type == "identifier":  # import x from './m'
                self.imports.append(self._mk_import(node, "from", spec, "default", text_of(part), scope))
            elif part.type == "namespace_import":  # import * as ns from './m'
                ident = next((c for c in part.named_children if c.type == "identifier"), None)
                if ident is not None:
                    self.imports.append(self._mk_import(node, "import", spec, None, text_of(ident), scope))
            elif part.type == "named_imports":
                for item in part.named_children:
                    if item.type != "import_specifier":
                        continue
                    name = item.child_by_field_name("name")
                    alias = item.child_by_field_name("alias")
                    if name is not None:
                        self.imports.append(self._mk_import(node, "from", spec, _ident_text(name),
                                                            _ident_text(alias or name), scope))

    def _require(self, decl, name_node, spec: str, scope: _Scope) -> None:
        if name_node.type == "identifier":
            self.imports.append(self._mk_import(decl, "import", spec, None, text_of(name_node), scope))
        elif name_node.type == "object_pattern":
            for item in name_node.named_children:
                if item.type == "shorthand_property_identifier_pattern":
                    n = text_of(item)
                    self.imports.append(self._mk_import(decl, "from", spec, n, n, scope))
                elif item.type == "pair_pattern":
                    key = item.child_by_field_name("key")
                    value = item.child_by_field_name("value")
                    if key is not None and value is not None and value.type == "identifier":
                        self.imports.append(self._mk_import(decl, "from", spec, text_of(key), text_of(value), scope))
        if scope.kind == "function":
            self._bind(name_node, scope)

    def _export(self, node, scope: _Scope) -> list:
        decl = node.child_by_field_name("declaration")
        if decl is not None:
            return [(decl, scope)]
        source = _string_value(node.child_by_field_name("source"))
        value = node.child_by_field_name("value")
        if value is not None:  # export default ...
            if value.type in _FUNC_VALUES:
                return self._function(value, value.child_by_field_name("name"), scope,
                                      name=_name_or(value, "default"), span=node, kind=FUNCTION)
            if value.type in _CLASS_VALUES:
                return self._class(value, value.child_by_field_name("name"), scope,
                                   name=_name_or(value, "default"), span=node)
            if value.type == "identifier":
                self.imports.append(self._mk_import(node, "alias", "", text_of(value), "default", scope))
                return [(value, scope)]
            if ("", "default") not in self._seen:
                self._seen.add(("", "default"))
                self._add(node, node, "default", VARIABLE, scope, signature=one_line(text_of(node), 160))
            return [(value, _Scope("default", "variable"))]
        clause = next((c for c in node.named_children if c.type == "export_clause"), None)
        if clause is None:
            if source is not None and any(c.type == "*" for c in node.children):  # export * from './m'
                self.imports.append(self._mk_import(node, "from", source, "*", "*", scope))
            return []
        for spec in clause.named_children:
            if spec.type != "export_specifier":
                continue
            name = spec.child_by_field_name("name")
            alias = spec.child_by_field_name("alias")
            if name is None:
                continue
            exported = _ident_text(alias or name)
            if source is not None:  # export { x as y } from './m'
                self.imports.append(self._mk_import(node, "from", source, _ident_text(name), exported, scope))
            elif exported != _ident_text(name):  # export { a as b }
                self.imports.append(self._mk_import(node, "alias", "", _ident_text(name), exported, scope))
                self._ref(name, _ident_text(name), None, scope)
        return []

    # -- chiamate e riferimenti ----------------------------------------------------------
    def _call(self, node, fn, scope: _Scope) -> None:
        if fn is None or fn.type in ("super", "import"):
            return
        name = receiver = None
        if fn.type == "identifier":
            name = text_of(fn)
            if name == "require":
                return
        elif fn.type == "member_expression":
            prop = fn.child_by_field_name("property")
            obj = fn.child_by_field_name("object")
            name = text_of(prop) if prop is not None else None
            receiver = one_line(text_of(obj), 200) if obj is not None else None
        elif fn.type == "subscript_expression":  # api['log'](...) come api.log(...); api[k](...) -> "[]"
            obj = fn.child_by_field_name("object")
            receiver = one_line(text_of(obj), 200) if obj is not None else None
            index = fn.child_by_field_name("index")
            name = (_string_value(index) if index is not None else None) or "[]"
        line, col = self.lines.start(fn)
        _, end_col = self.lines.end(fn)
        self.calls.append(Call(self.path, line, col, end_col, one_line(text_of(fn), 200),
                               name, receiver, scope.qualname))
        if fn.type == "member_expression" and receiver and _DOTTED.fullmatch(receiver):
            head = _head_identifier(fn)
            if head is not None:
                self._ref(head, text_of(head), None, scope)

    def _member(self, node, scope: _Scope) -> None:
        parent = node.parent
        if parent is not None and parent.type == "member_expression" and parent.child_by_field_name("object") == node:
            return
        if parent is not None and parent.type in ("call_expression", "new_expression") and \
                (parent.child_by_field_name("function") == node or parent.child_by_field_name("constructor") == node):
            return
        if parent is not None and parent.type == "assignment_expression" and parent.child_by_field_name("left") == node:
            return
        text = text_of(node)
        if not _DOTTED.fullmatch(text.replace("this.", "this_.", 1) if text.startswith("this.") else text):
            return
        head = _head_identifier(node)
        if head is not None:
            self._ref(head, text_of(head), None, scope)
        obj = node.child_by_field_name("object")
        prop = node.child_by_field_name("property")
        if obj is not None and prop is not None:
            self._ref(node, text_of(prop), one_line(text_of(obj), 200), scope)

    def _ref(self, node, name: str, receiver: str | None, scope: _Scope) -> None:
        if receiver is None and name in JS_GLOBALS:
            return
        line, col = self.lines.start(node)
        _, end_col = self.lines.end(node)
        text = f"{receiver}.{name}" if receiver else name
        self._refs.append(Call(self.path, line, col, end_col, text, name, receiver, scope.qualname, "ref"))

    def _bind(self, target, scope: _Scope) -> None:
        if target is None or scope.kind not in ("function", "variable"):
            return
        stack = [target]
        while stack:
            n = stack.pop()
            if n.type in ("identifier", "shorthand_property_identifier_pattern"):
                self._locals[scope.qualname].add(text_of(n))
            elif n.type == "pair_pattern":
                v = n.child_by_field_name("value")
                if v is not None:
                    stack.append(v)
            elif n.type == "assignment_pattern":
                left = n.child_by_field_name("left")
                if left is not None:
                    stack.append(left)
            elif n.type in _PATTERNS or n.type in ("formal_parameters", "lexical_declaration",
                                                   "variable_declaration", "variable_declarator"):
                if n.type == "variable_declarator":
                    name = n.child_by_field_name("name")
                    if name is not None:
                        stack.append(name)
                else:
                    stack.extend(n.named_children)

    def finish_refs(self) -> list[Call]:
        out = []
        for ref in self._refs:
            head = ref.name if ref.receiver is None else ref.receiver.split(".")[0]
            if head == "this" and ref.receiver is not None:
                out.append(ref)
                continue
            q, local = ref.caller, False
            while q:
                if q in self._func_scopes and head in self._locals.get(q, ()):
                    local = True
                    break
                q = q.rpartition(".")[0]
            if not local:
                out.append(ref)
        return out


def _value_hint(value) -> str | None:
    """Che cosa produce un'espressione: new X() / f() -> "call:...", this -> "self", x -> "var:x"."""
    if value is None:
        return None
    while value.type == "parenthesized_expression" and value.named_children:
        value = value.named_children[0]
    if value.type == "await_expression" and value.named_children:
        value = value.named_children[-1]
    fn = None
    if value.type == "new_expression":
        fn = value.child_by_field_name("constructor")
    elif value.type == "call_expression":
        fn = value.child_by_field_name("function")
    elif value.type == "this":
        return "self"
    elif value.type == "identifier":
        return "var:" + text_of(value)
    if fn is not None and fn.type in ("identifier", "member_expression"):
        text = one_line(text_of(fn), 200)
        if len(text) < 200:
            return "call:" + text
    return None


_JSDOC_RETURNS = re.compile(r"@returns?\s*\{\s*([^}]+?)\s*\}")


def _jsdoc_returns(node) -> str | None:
    """@returns {Carrello} nel commento JSDoc: il tipo restituito (solo un nome semplice)."""
    target = node.parent if node.parent is not None and node.parent.type == "export_statement" else node
    prev = target.prev_named_sibling
    if prev is None or prev.type != "comment":
        return None
    m = _JSDOC_RETURNS.search(text_of(prev))
    if not m:
        return None
    parts = [p.strip() for p in m.group(1).split("|") if p.strip() not in ("null", "undefined", "")]
    if len(parts) != 1:
        return None
    t = parts[0]
    if t.startswith("Promise<") and t.endswith(">"):
        t = t[8:-1].strip()
    return t if _DOTTED.fullmatch(t) else None


def _require_spec(value) -> str | None:
    if value is None or value.type != "call_expression":
        return None
    fn = value.child_by_field_name("function")
    args = value.child_by_field_name("arguments")
    if fn is None or fn.type != "identifier" or text_of(fn) != "require" or args is None:
        return None
    first = args.named_children[0] if args.named_children else None
    return _string_value(first)


def _ident_text(node) -> str:
    return _string_value(node) if node.type == "string" else text_of(node)


def _name_or(node, default: str) -> str:
    n = node.child_by_field_name("name")
    return text_of(n) if n is not None else default


def _head_identifier(node):
    while node is not None and node.type == "member_expression":
        node = node.child_by_field_name("object")
    return node if node is not None and node.type == "identifier" else None


def _param_names(params) -> list[str]:
    if params is None:
        return []
    if params.type == "identifier":  # x => ...
        return [text_of(params)]
    out = []
    for p in params.named_children:
        if p.type == "identifier":
            out.append(text_of(p))
        elif p.type == "assignment_pattern":
            left = p.child_by_field_name("left")
            out.append(text_of(left) if left is not None else text_of(p))
        elif p.type == "rest_pattern":
            out.append("..." + "".join(text_of(c) for c in p.named_children))
        else:
            out.append(one_line(text_of(p), 40))
    return out


_BINDING_PARENTS = {"formal_parameters", "rest_pattern", "array_pattern", "object_pattern",
                    "import_specifier", "namespace_import", "import_clause", "export_specifier",
                    "labeled_statement", "break_statement", "continue_statement", "catch_clause",
                    "function_declaration", "generator_function_declaration", "class_declaration",
                    "method_definition", "class", "function_expression", "generator_function"}


def _is_binding(node) -> bool:
    p = node.parent
    if p is None:
        return True
    t = p.type
    if t in ("member_expression",):
        return True  # gestito da _member / _call
    if t in ("call_expression", "new_expression") and \
            (p.child_by_field_name("function") == node or p.child_by_field_name("constructor") == node):
        return True
    if t == "variable_declarator" and p.child_by_field_name("name") == node:
        return True
    if t == "assignment_pattern" and p.child_by_field_name("left") == node:
        return True
    if t == "pair_pattern" and p.child_by_field_name("value") == node:
        return True
    if t == "arrow_function" and p.child_by_field_name("parameter") == node:
        return True
    if t == "assignment_expression" and p.child_by_field_name("left") == node:
        return True
    if t in ("for_in_statement",) and p.child_by_field_name("left") == node:
        return True
    if t in _BINDING_PARENTS:
        # in queste strutture l'identificatore è un nome che viene dichiarato, tranne il
        # valore di "extends" (class_heritage, gestito sotto) e il corpo delle funzioni
        return t not in ("class", "function_expression") or p.child_by_field_name("name") == node
    return False
