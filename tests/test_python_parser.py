import pytest

from studycode.core.model import ATTRIBUTE, CLASS, FUNCTION, METHOD, VARIABLE
from studycode.core.parsers import get_parser
from studycode.core.parsers.python import module_name_for

SRC = '''"""Modulo."""
import os, sys as s
import os.path
from .pkg.util import saluta as hi, Altro
from . import mod
from x import *
X = 1
a, (b, c) = 2, (3, 4)
città = d = "è"
def f(x, *args, y: int = 2, **kw) -> int:
    """Fa f.

    Dettagli."""
    loc = 3
    hi(x)
    os.path.join(x)
    return handlers[x]()
class C(Base, mod.Mixin, metaclass=M):
    """Classe C."""
    attr = 3
    def __init__(self, v):
        self.v = v
        self.v = 2
    @property
    @app.route("/è")
    async def m(self):
        self.n()
        def inner(): pass
        return lambda z: f(z)
    @staticmethod
    def st(a): a.x = 1
def f(): pass
def rotto(:
    pass
'''


@pytest.fixture(scope="module")
def parsed():
    return get_parser("python").parse(SRC, "pkg/mod.py")


def by_qual(parsed):
    out = {}
    for s in parsed.symbols:
        out.setdefault(s.qualname, s)  # in caso di ridefinizione tiene la prima
    return out


def test_kinds(parsed):
    syms = by_qual(parsed)
    assert syms["f"].kind == FUNCTION
    assert syms["C"].kind == CLASS
    assert syms["C.__init__"].kind == METHOD
    assert syms["C.m.inner"].kind == FUNCTION
    assert syms["X"].kind == VARIABLE
    assert syms["C.attr"].kind == ATTRIBUTE
    assert syms["C.v"].kind == ATTRIBUTE      # self.v nel costruttore
    assert "loc" not in syms                   # le variabili locali non entrano
    assert "a.x" not in syms and "C.x" not in syms  # in un staticmethod "a" non è self


def test_unpacking_and_chained_assignment(parsed):
    assert {"a", "b", "c", "città", "d"} <= set(by_qual(parsed))


def test_function_details(parsed):
    f = by_qual(parsed)["f"]
    assert f.signature == "def f(x, *args, y: int = 2, **kw) -> int"
    assert f.params == ["x", "*args", "y", "**kw"]
    assert f.doc == "Fa f."
    assert (f.line, f.name_line, f.name_col) == (10, 10, 5)


def test_class_and_method_details(parsed):
    syms = by_qual(parsed)
    assert syms["C"].bases == ["Base", "mod.Mixin"]
    assert syms["C"].doc == "Classe C."
    m = syms["C.m"]
    assert m.is_async and m.decorators == ["property", 'app.route("/è")']
    assert m.signature.startswith("async def m")


def test_redefinition_gets_distinct_id(parsed):
    ids = [s.id for s in parsed.symbols if s.qualname == "f"]
    assert ids == ["pkg/mod.py::f", "pkg/mod.py::f@32"]


def test_imports(parsed):
    imps = {(i.module, i.name, i.bound) for i in parsed.imports}
    assert ("os", None, "os") in imps
    assert ("sys", None, "s") in imps
    assert ("os.path", None, "os") in imps
    assert (".pkg.util", "saluta", "hi") in imps
    assert (".", "mod", "mod") in imps
    assert ("x", "*", "*") in imps


def test_calls_and_callers(parsed):
    calls = {(c.caller, c.text) for c in parsed.calls}
    assert ("f", "hi") in calls
    assert ("f", "os.path.join") in calls
    assert ("C", "app.route") in calls          # il decoratore si valuta nella classe
    assert ("C.m", "self.n") in calls
    assert ("C.m", "f") in calls                # dentro la lambda: conta la funzione che la contiene
    join = next(c for c in parsed.calls if c.text == "os.path.join")
    assert (join.name, join.receiver) == ("join", "os.path")
    assert any(c.text == "handlers[x]" and c.name == "[]" and c.receiver == "handlers" for c in parsed.calls)


def test_syntax_errors_do_not_stop_parsing(parsed):
    assert parsed.errors >= 1
    assert "rotto" in by_qual(parsed)


def test_columns_follow_the_editor_on_non_ascii():
    fi = get_parser("python").parse('a = "😀"; b = 1\n', "m.py")
    b = next(s for s in fi.symbols if s.name == "b")
    assert b.name_col == 11  # l'emoji conta 2 colonne nell'editor


def test_scope_ranges(parsed):
    c = by_qual(parsed)["C"]
    assert c.contains(26, 9) and not c.contains(33, 1)


@pytest.mark.parametrize("path,module", [
    ("pkg/util.py", "pkg.util"),
    ("pkg/__init__.py", "pkg"),
    ("main.py", "main"),
    ("__init__.py", None),
    ("script.sh", None),
])
def test_module_names(path, module):
    assert module_name_for(path) == module
