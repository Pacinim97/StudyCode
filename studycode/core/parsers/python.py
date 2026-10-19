"""Parser Python: estrae simboli, import e chiamate da un file .py con tree-sitter.

Cosa entra nell'indice:
- classi, funzioni, metodi (anche annidati), con firma, docstring e decoratori;
- variabili a livello di modulo e attributi di classe;
- attributi assegnati come self.x dentro i metodi (attributi dell'istanza);
- tutti gli import, con il nome che creano nel file;
- tutte le chiamate, con la funzione o classe che le contiene;
- gli usi per riferimento di nomi non locali: una funzione passata come argomento
  (map(formatta, lista)), restituita, assegnata, usata come base o annotazione.

Le variabili e costanti di modulo sono nodi come le funzioni: quello che sta a destra
di `formatta = crea_formatter("CVE")` (chiamate e riferimenti) appartiene a `formatta`,
così si vede l'arco "creata da". Una lambda assegnata a un nome è una funzione.
Le variabili locali delle funzioni non entrano: renderebbero l'indice rumoroso.
"""
from __future__ import annotations

import builtins
import re
from collections import defaultdict

import tree_sitter as ts
import tree_sitter_python as tsp

from ..model import ATTRIBUTE, CLASS, FUNCTION, METHOD, VARIABLE, Assign, Call, FileIndex, Import, Symbol
from .base import LineMap, count_errors, one_line, text_of

_LANGUAGE = ts.Language(tsp.language())

_PATTERN_TYPES = {"pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern"}
_TYPE_NAME = re.compile(r"[A-Za-z_][\w.]*")
_TYPE_WRAPPERS = {"Optional", "typing.Optional", "Final", "typing.Final", "Annotated", "typing.Annotated"}
_DOTTED = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*")
_BUILTINS = frozenset(dir(builtins))
_PARAM_PARENTS = {"parameters", "lambda_parameters", "typed_parameter"}
_TARGET_WRAPPERS = {"pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern",
                    "parenthesized_expression", "as_pattern_target"}


def module_name_for(path: str) -> str | None:
    """'pkg/util.py' -> 'pkg.util'; 'pkg/__init__.py' -> 'pkg'."""
    if not path.endswith((".py", ".pyi", ".pyw")):
        return None
    stem = path.rsplit(".", 1)[0]
    parts = [p for p in stem.split("/") if p]
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts) if parts else None


class _Scope:
    __slots__ = ("qualname", "kind", "self_name", "class_qualname")

    def __init__(self, qualname="", kind="module", self_name=None, class_qualname=None):
        self.qualname = qualname
        self.kind = kind                    # module | class | function | variable
        self.self_name = self_name          # primo parametro di un metodo ("self")
        self.class_qualname = class_qualname  # classe del metodo, per gli attributi self.x


class PythonParser:
    language = "python"

    def __init__(self) -> None:
        self._parser = ts.Parser(_LANGUAGE)

    def parse(self, text: str, path: str) -> FileIndex:
        source = text.encode("utf-8")
        tree = self._parser.parse(source)
        root = tree.root_node
        walker = _Walker(path, LineMap(source))
        walker.run(root)
        index = FileIndex(path=path, language=self.language, module=module_name_for(path))
        index.symbols = sorted(walker.symbols, key=lambda s: (s.line, s.col))
        index.imports = walker.imports
        index.calls = walker.calls
        index.refs = walker.finish_refs()
        index.assigns = walker.assigns
        index.errors = count_errors(root)
        index.lines = walker.lines.line_count
        return index


class _Walker:
    def __init__(self, path: str, lines: LineMap) -> None:
        self.path = path
        self.lines = lines
        self.symbols: list[Symbol] = []
        self.imports: list[Import] = []
        self.calls: list[Call] = []
        self.assigns: list[Assign] = []
        self._ids: set[str] = set()
        self._seen_vars: set[tuple[str, str]] = set()  # (contenitore, nome) già registrati
        self._refs: list[Call] = []
        self._locals: dict[str, set[str]] = defaultdict(set)  # nomi locali per funzione
        self._func_scopes: set[str] = set()
        self._sym_by_qual: dict[str, Symbol] = {}

    # -- giro principale (iterativo: niente limiti di ricorsione) --------------
    def run(self, root) -> None:
        stack: list[tuple[object, _Scope]] = [(root, _Scope())]
        while stack:
            node, scope = stack.pop()
            kids = self._visit(node, scope)
            # in ordine inverso, così i figli vengono visitati dall'alto in basso
            for child, child_scope in reversed(kids):
                stack.append((child, child_scope))

    def _visit(self, node, scope: _Scope) -> list:
        t = node.type
        if t == "decorated_definition":
            decorators = [one_line(text_of(d)[1:], 120) for d in node.children if d.type == "decorator"]
            definition = node.child_by_field_name("definition")
            kids = [(d, scope) for d in node.children if d.type == "decorator"]
            if definition is not None:
                kids += self._definition(definition, scope, decorators)
            return kids
        if t in ("function_definition", "class_definition"):
            return self._definition(node, scope, [])
        if t == "import_statement":
            self._import(node, scope)
            return []
        if t == "import_from_statement":
            self._import_from(node, scope)
            return []
        if t == "identifier":
            if not _is_binding(node):
                self._ref(node, text_of(node), None, scope)
            return []
        if t == "attribute":
            self._attribute(node, scope)
        elif t == "call":
            self._call(node, scope)
        elif t == "assignment":
            var_scope = self._assignment(node, scope)
            if var_scope is not None:  # x = ...: ciò che sta a destra appartiene a x
                right = node.child_by_field_name("right")
                left = node.child_by_field_name("left")
                return [(c, scope if c == left else var_scope) for c in node.named_children]
        elif t in ("for_statement", "for_in_clause"):
            self._bind(node.child_by_field_name("left"), scope)
        elif t == "named_expression":
            self._bind(node.child_by_field_name("name"), scope)
        elif t == "as_pattern":
            self._bind(node.child_by_field_name("alias"), scope)
        elif t == "lambda":
            self._bind(node.child_by_field_name("parameters"), scope)
        elif t == "return_statement" and scope.kind == "function" and node.named_children:
            sym = self._sym_by_qual.get(scope.qualname)
            hint = _value_hint(node.named_children[0], scope.self_name)
            if sym is not None and hint and hint not in sym.returns:
                sym.returns.append(hint)
        elif t in ("global_statement", "nonlocal_statement"):
            return []
        elif t == "dictionary" and scope.kind == "variable" and node.parent is not None \
                and node.parent.type == "assignment":
            return self._dict_members(node, scope)  # AZIONI = {"cve": formatta, ...}
        return [(c, scope) for c in node.named_children]

    def _dict_members(self, node, scope: _Scope) -> list:
        """I valori di un dizionario di modulo diventano membri del nodo: AZIONI["cve"]() -> formatta."""
        kids = []
        for pair in node.named_children:
            key = pair.child_by_field_name("key") if pair.type == "pair" else None
            value = pair.child_by_field_name("value") if pair.type == "pair" else None
            kname = _string_literal(key)
            if kname is None or value is None:
                kids.append((pair, scope))
                continue
            if value.type == "lambda" and kname.isidentifier():
                params = _param_names(value.child_by_field_name("parameters"))
                sym = self._add(pair, key, kname, f"{scope.qualname}.{kname}", FUNCTION, _Scope(scope.qualname),
                                params=params, signature=one_line(f"{kname}: lambda {', '.join(params)}", 160))
                inner = _Scope(sym.qualname, "variable")
                self._func_scopes.add(sym.qualname)
                self._locals[sym.qualname].update(p.lstrip("*") for p in params)
                kids.append((value, inner))
                continue
            if value.type in ("identifier", "attribute") and _DOTTED.fullmatch(text_of(value)):
                self.assigns.append(Assign(self.path, pair.start_point[0] + 1, scope.qualname, kname,
                                           text_of(value), "member"))
            kids.append((pair, scope))  # il valore resta anche un uso ("usa formatta")
        return kids

    # -- definizioni ---------------------------------------------------------
    def _definition(self, node, scope: _Scope, decorators: list[str]) -> list:
        name_node = node.child_by_field_name("name")
        body = node.child_by_field_name("body")
        if name_node is None:
            return [(c, scope) for c in node.named_children]
        name = text_of(name_node)
        qualname = f"{scope.qualname}.{name}" if scope.qualname else name
        kids: list = []

        if node.type == "class_definition":
            bases_node = node.child_by_field_name("superclasses")
            bases = []
            if bases_node is not None:
                bases = [one_line(text_of(b), 120) for b in bases_node.named_children
                         if b.type != "keyword_argument"]
                kids.append((bases_node, _Scope(qualname, "class")))  # la classe "usa" le sue basi
            self._add(node, name_node, name, qualname, CLASS, scope,
                      signature=f"class {name}" + (f"({', '.join(bases)})" if bases else ""),
                      doc=_docstring(body), decorators=decorators, bases=bases)
            inner = _Scope(qualname, "class")
        else:
            params_node = node.child_by_field_name("parameters")
            ret = node.child_by_field_name("return_type")
            is_async = bool(node.children) and node.children[0].type == "async"
            params = _param_names(params_node)
            kind = METHOD if scope.kind == "class" else FUNCTION
            sig = f"{'async ' if is_async else ''}def {name}{text_of(params_node) if params_node else '()'}"
            if ret is not None:
                sig += f" -> {text_of(ret)}"
            fsym = self._add(node, name_node, name, qualname, kind, scope,
                             signature=one_line(sig), doc=_docstring(body), params=params,
                             decorators=decorators, is_async=is_async)
            ann = _type_from_annotation(text_of(ret)) if ret is not None else None
            if ann:
                fsym.returns.append("ann:" + ann)
            self_name = None
            class_qualname = None
            if kind == METHOD and params and not params[0].startswith("*") \
                    and "staticmethod" not in decorators:
                self_name, class_qualname = params[0], scope.qualname
            inner = _Scope(qualname, "function", self_name, class_qualname)
            self._func_scopes.add(qualname)
            self._locals[qualname].update(p.lstrip("*") for p in params)
            for pname, ann in _param_annotations(params_node):
                self._hint(node.start_point[0] + 1, qualname, pname, ann, "annotation")
            # valori predefiniti e annotazioni: per il grafo appartengono alla funzione
            for extra in (params_node, ret):
                if extra is not None:
                    kids.append((extra, inner))
        if body is not None:
            kids.append((body, inner))
        return kids

    def _add(self, node, name_node, name, qualname, kind, scope, **extra) -> Symbol:
        sid = f"{self.path}::{qualname}"
        if sid in self._ids:  # ridefinizione con lo stesso nome (es. in un if/else)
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

    # -- variabili e attributi --------------------------------------------------
    def _assignment(self, node, scope: _Scope) -> _Scope | None:
        if scope.kind in ("function", "module"):
            self._assign_hint(node, scope)
        if scope.kind == "function":
            self._bind(node.child_by_field_name("left"), scope)
        var_scope = None
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        if scope.kind in ("module", "class") and left is not None and left.type == "identifier" \
                and (right is None or right.type != "assignment"):
            name = text_of(left)
            var_scope = _Scope(f"{scope.qualname}.{name}" if scope.qualname else name, "variable")
            if right is not None and right.type == "lambda":  # f = lambda x: ...  è una funzione
                params = _param_names(right.child_by_field_name("parameters"))
                self._add_var(node, left, name, scope.qualname, FUNCTION, params=params,
                              signature=one_line(f"{name} = lambda {', '.join(params)}", 160))
                lsym = self._sym_by_qual.get(var_scope.qualname)
                hint = _value_hint(right.child_by_field_name("body"), None)
                if lsym is not None and hint:
                    lsym.returns.append(hint)
                self._func_scopes.add(var_scope.qualname)
                self._locals[var_scope.qualname].update(p.lstrip("*") for p in params)
                return var_scope
        targets = []
        current = node
        while current is not None and current.type == "assignment":  # a = b = 1
            left = current.child_by_field_name("left")
            if left is not None:
                targets.append(left)
            current = current.child_by_field_name("right")
        for left in targets:
            for target in _flatten_targets(left):
                if target.type == "identifier" and scope.kind in ("module", "class"):
                    kind = VARIABLE if scope.kind == "module" else ATTRIBUTE
                    self._add_var(node, target, text_of(target), scope.qualname, kind)
                elif (target.type == "attribute" and scope.self_name
                      and scope.class_qualname is not None):
                    obj = target.child_by_field_name("object")
                    attr = target.child_by_field_name("attribute")
                    if obj is not None and attr is not None and obj.type == "identifier" \
                            and text_of(obj) == scope.self_name:
                        self._add_var(node, attr, text_of(attr), scope.class_qualname, ATTRIBUTE)
                        hint = _value_hint(node.child_by_field_name("right"), None)
                        if hint and hint.startswith("call:"):  # self.carrello = Carrello()
                            self.assigns.append(Assign(self.path, node.start_point[0] + 1, scope.class_qualname,
                                                       text_of(attr), hint[5:], "attr"))
        return var_scope

    def _assign_hint(self, node, scope: _Scope) -> None:
        """Ricorda `x = Classe(...)` e `x: Classe` per capire più avanti su cosa si chiama x.metodo()."""
        left = node.child_by_field_name("left")
        if left is None or left.type != "identifier":
            return
        name = text_of(left)
        line = node.start_point[0] + 1
        type_node = node.child_by_field_name("type")
        if type_node is not None:
            self._hint(line, scope.qualname, name, text_of(type_node), "annotation")
            return
        hint = _value_hint(node.child_by_field_name("right"), None)
        if hint and hint.startswith("call:"):  # c = Carrello() / c = crea() / c = Carrello().aggiungi(1)
            self.assigns.append(Assign(self.path, line, scope.qualname, name, hint[5:], "call"))

    def _hint(self, line: int, scope: str, name: str, annotation: str, kind: str) -> None:
        value = _type_from_annotation(annotation)
        if value:
            self.assigns.append(Assign(self.path, line, scope, name, value, kind))

    def _add_var(self, node, name_node, name, container: str, kind: str, **extra) -> None:
        key = (container, name)
        if key in self._seen_vars:
            return  # conta solo la prima assegnazione
        self._seen_vars.add(key)
        qualname = f"{container}.{name}" if container else name
        stmt = node.parent if node.parent is not None and node.parent.type == "expression_statement" else node
        extra.setdefault("signature", one_line(text_of(stmt), 160))
        self._add(stmt, name_node, name, qualname, kind, _Scope(container), **extra)

    # -- riferimenti ------------------------------------------------------------
    def _bind(self, target, scope: _Scope) -> None:
        """Nomi che diventano locali della funzione (assegnazioni, for, with ... as, :=, lambda)."""
        if target is None or scope.kind not in ("function", "variable"):
            return
        stack = [target]
        while stack:
            n = stack.pop()
            if n.type == "identifier":
                self._locals[scope.qualname].add(text_of(n))
            elif n.type in _TARGET_WRAPPERS or n.type in _PARAM_PARENTS or n.type in (
                    "default_parameter", "typed_default_parameter", "dictionary_splat_pattern"):
                if n.type in ("default_parameter", "typed_default_parameter"):
                    name = n.child_by_field_name("name")
                    if name is not None:
                        stack.append(name)
                else:
                    stack.extend(n.named_children)

    def _ref(self, node, name: str, receiver: str | None, scope: _Scope) -> None:
        if receiver is None and name in _BUILTINS:
            return
        line, col = self.lines.start(node)
        _, end_col = self.lines.end(node)
        text = f"{receiver}.{name}" if receiver else name
        self._refs.append(Call(self.path, line, col, end_col, text, name, receiver, scope.qualname, "ref"))

    def _attribute(self, node, scope: _Scope) -> None:
        parent = node.parent
        if parent is not None and parent.type == "attribute" and parent.child_by_field_name("object") == node:
            return  # fa parte di una catena più lunga: la registra il nodo esterno
        if parent is not None and parent.type == "call" and parent.child_by_field_name("function") == node:
            return  # è una chiamata: la registra _call
        if parent is not None and parent.type == "decorator":
            return  # @modulo.decoratore: è l'arco "decorata da", calcolato a parte
        text = text_of(node)
        if not _DOTTED.fullmatch(text):
            return
        obj = node.child_by_field_name("object")
        attr = node.child_by_field_name("attribute")
        head = _head_identifier(node)
        if head is not None:
            self._ref(head, text_of(head), None, scope)  # usare x.y è anche usare x
        if obj is not None and attr is not None:
            self._ref(node, text_of(attr), one_line(text_of(obj), 200), scope)

    def finish_refs(self) -> list[Call]:
        """Toglie i riferimenti a nomi locali della funzione (o delle funzioni che la contengono)."""
        out = []
        for ref in self._refs:
            if ref.receiver is None:
                q = ref.caller
                local = False
                while q:
                    if q in self._func_scopes and ref.name in self._locals.get(q, ()):
                        local = True
                        break
                    q = q.rpartition(".")[0]
                if local:
                    continue
            elif ref.receiver.split(".")[0] in self._locals.get(ref.caller, ()) \
                    and ref.receiver.split(".")[0] not in ("self", "cls"):
                continue  # x.y con x locale: il tipo di x non è noto, sarebbe solo rumore
            out.append(ref)
        return out

    # -- import -------------------------------------------------------------
    def _import(self, node, scope: _Scope) -> None:
        line, col = self.lines.start(node)
        for item in node.children_by_field_name("name"):
            if item.type == "aliased_import":
                module = text_of(item.child_by_field_name("name"))
                bound = text_of(item.child_by_field_name("alias"))
            else:
                module = text_of(item)
                bound = module.split(".")[0]
            self.imports.append(Import(self.path, line, col, "import", module, None, bound, scope.qualname))

    def _import_from(self, node, scope: _Scope) -> None:
        line, col = self.lines.start(node)
        module_node = node.child_by_field_name("module_name")
        module = text_of(module_node) if module_node is not None else ""
        names = node.children_by_field_name("name")
        if any(c.type == "wildcard_import" for c in node.children):
            self.imports.append(Import(self.path, line, col, "from", module, "*", "*", scope.qualname))
        for item in names:
            if item.type == "aliased_import":
                name = text_of(item.child_by_field_name("name"))
                bound = text_of(item.child_by_field_name("alias"))
            else:
                name = bound = text_of(item)
            self.imports.append(Import(self.path, line, col, "from", module, name, bound, scope.qualname))

    # -- chiamate -----------------------------------------------------------
    def _call(self, node, scope: _Scope) -> None:
        fn = node.child_by_field_name("function")
        if fn is None:
            return
        name = receiver = None
        if fn.type == "identifier":
            name = text_of(fn)
        elif fn.type == "attribute":
            attr = fn.child_by_field_name("attribute")
            obj = fn.child_by_field_name("object")
            name = text_of(attr) if attr is not None else None
            receiver = one_line(text_of(obj), 200) if obj is not None else None
        elif fn.type == "subscript":  # AZIONI["cve"](...) come AZIONI.cve(...); AZIONI[k](...) -> "[]"
            value = fn.child_by_field_name("value")
            receiver = one_line(text_of(value), 200) if value is not None else None
            name = _string_literal(fn.child_by_field_name("subscript")) or "[]"
        line, col = self.lines.start(fn)
        _, end_col = self.lines.end(fn)
        self.calls.append(Call(self.path, line, col, end_col, one_line(text_of(fn), 200),
                               name, receiver, scope.qualname))
        if fn.type == "attribute" and receiver and _DOTTED.fullmatch(receiver):
            head = _head_identifier(fn)
            if head is not None:  # x.metodo(): anche x è usato
                self._ref(head, text_of(head), None, scope)


def _value_hint(value, self_name) -> str | None:
    """Che cosa produce un'espressione, per dedurre i tipi: chiamata, self o una variabile."""
    if value is None:
        return None
    if value.type == "call":
        fn = value.child_by_field_name("function")
        if fn is not None and fn.type in ("identifier", "attribute"):
            text = one_line(text_of(fn), 200)
            if "\n" not in text and len(text) < 200:
                return "call:" + text
        return None
    if value.type == "identifier":
        name = text_of(value)
        return "self" if self_name and name == self_name else "var:" + name
    return None


def _string_literal(node) -> str | None:
    """Il contenuto di una stringa semplice ("cve"); None se non è una stringa costante."""
    if node is None or node.type != "string":
        return None
    if any(c.type == "interpolation" for c in node.named_children):
        return None
    return "".join(text_of(c) for c in node.named_children if c.type == "string_content")


def _head_identifier(node):
    """L'identificatore più a sinistra di una catena a.b.c."""
    while node is not None and node.type == "attribute":
        node = node.child_by_field_name("object")
    return node if node is not None and node.type == "identifier" else None


def _is_binding(node) -> bool:
    """True se l'identificatore definisce un nome invece di usarlo (o è gestito altrove)."""
    p = node.parent
    if p is None:
        return True
    t = p.type
    if t in ("attribute", "global_statement", "nonlocal_statement", "dotted_name", "aliased_import",
             "as_pattern_target", "keyword_separator", "decorator") or t in _PARAM_PARENTS:
        return True
    if t == "call" and p.child_by_field_name("function") == node:
        return True
    if t in ("list_splat_pattern", "dictionary_splat_pattern") and p.parent is not None \
            and p.parent.type in _PARAM_PARENTS:
        return True
    if t in ("function_definition", "class_definition", "keyword_argument", "default_parameter",
             "typed_default_parameter", "named_expression") and p.child_by_field_name("name") == node:
        return True
    if p.child_by_field_name("alias") == node:
        return True
    # a sinistra di un'assegnazione o di un for, anche dentro (a, b) = ...
    child, q = node, p
    while q is not None:
        if q.type in ("assignment", "augmented_assignment", "for_statement", "for_in_clause") \
                and q.child_by_field_name("left") == child:
            return True
        if q.type not in _TARGET_WRAPPERS:
            return False
        child, q = q, q.parent
    return False


def _flatten_targets(node):
    if node.type in _PATTERN_TYPES:
        for child in node.named_children:
            yield from _flatten_targets(child)
    else:
        yield node


def _param_names(params) -> list[str]:
    if params is None:
        return []
    names = []
    for p in params.named_children:
        t = p.type
        if t == "identifier":
            names.append(text_of(p))
        elif t in ("default_parameter", "typed_default_parameter"):
            n = p.child_by_field_name("name")
            if n is not None:
                names.append(text_of(n))
        elif t == "typed_parameter":
            inner = next((c for c in p.named_children if c.type in
                          ("identifier", "list_splat_pattern", "dictionary_splat_pattern")), None)
            if inner is not None:
                names.extend(_param_names_from(inner))
        elif t in ("list_splat_pattern", "dictionary_splat_pattern"):
            names.extend(_param_names_from(p))
    return names


def _param_names_from(node) -> list[str]:
    if node.type == "identifier":
        return [text_of(node)]
    ident = next((c for c in node.named_children if c.type == "identifier"), None)
    if ident is None:
        return []
    prefix = "*" if node.type == "list_splat_pattern" else "**"
    return [prefix + text_of(ident)]


def _param_annotations(params) -> list[tuple[str, str]]:
    out = []
    if params is None:
        return out
    for p in params.named_children:
        if p.type not in ("typed_parameter", "typed_default_parameter"):
            continue
        type_node = p.child_by_field_name("type")
        name_node = p.child_by_field_name("name") if p.type == "typed_default_parameter" else \
            next((c for c in p.named_children if c.type == "identifier"), None)
        if type_node is not None and name_node is not None:
            out.append((text_of(name_node), text_of(type_node)))
    return out


def _type_from_annotation(text: str) -> str | None:
    """'Cane' -> 'Cane'; 'Optional[Cane]' / 'Cane | None' / "'Cane'" -> 'Cane'; 'list[Cane]' -> None."""
    t = text.strip().strip("'\"").strip()
    if "|" in t:
        parts = [p.strip() for p in t.split("|") if p.strip() not in ("None", "")]
        if len(parts) != 1:
            return None
        t = parts[0]
    if "[" in t:
        head, _, inner = t.partition("[")
        if head.strip() not in _TYPE_WRAPPERS:
            return None
        t = inner.rsplit("]", 1)[0].split(",")[0].strip().strip("'\"")
    return t if _TYPE_NAME.fullmatch(t) and t != "None" else None


def _docstring(body) -> str | None:
    if body is None or not body.named_children:
        return None
    first = body.named_children[0]
    if first.type != "expression_statement" or not first.named_children:
        return None
    string = first.named_children[0]
    if string.type != "string":
        return None
    content = "".join(text_of(c) for c in string.named_children if c.type == "string_content")
    for line in content.splitlines():
        if line.strip():
            return one_line(line, 200)
    return None
