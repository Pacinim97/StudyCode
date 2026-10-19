from pathlib import Path

import pytest

from studycode.api import Api
from studycode.core.index import Indexer
from studycode.core.parsers import get_parser
from studycode.core.parsers.python import _type_from_annotation
from studycode.core.resolver import CERTAIN, EXTERNAL, PROBABLE, UNKNOWN, Resolver
from studycode.core.workspace import Workspace
from studycode.settings import Settings

FIXTURE = Path(__file__).parent / "fixtures" / "py_rel"


@pytest.fixture(scope="module")
def built():
    indexer = Indexer()
    indexer.start(Workspace(FIXTURE))
    indexer.wait(10)
    return indexer.index, Resolver(indexer.index)


def resolved(built, path, text):
    ix, r = built
    call = next(c for c in ix.file(path).calls if c.text == text)
    res = r.resolve(call)
    return res.confidence, [t.qualname for t in res.targets], res.label


@pytest.mark.parametrize("path,text,expected", [
    ("main.py", "Carrello", (CERTAIN, ["Carrello"])),                    # from x import Classe
    ("main.py", "Prodotto.gratis", (CERTAIN, ["Prodotto.gratis"])),      # re-export in __init__.py
    ("main.py", "c.aggiungi", (CERTAIN, ["Carrello.aggiungi"])),         # c = Carrello()
    ("main.py", "avvia", (CERTAIN, ["avvia"])),                          # codice di modulo
    ("negozio/carrello.py", "fmt", (CERTAIN, ["formatta"])),             # alias di import
    ("negozio/carrello.py", "prodotti.Prodotto", (CERTAIN, ["Prodotto"])),  # modulo.Classe
    ("negozio/prodotti.py", "self.nome_completo", (CERTAIN, ["Base.nome_completo"])),
    ("negozio/prodotti.py", "super().descrivi", (CERTAIN, ["Base.descrivi"])),
    ("negozio/prodotti.py", "arrotonda", (CERTAIN, ["formatta.arrotonda"])),  # funzione annidata
    ("negozio/prodotti.py", "cls", (CERTAIN, ["Prodotto"])),             # cls(...) in un classmethod
])
def test_certain_links(built, path, text, expected):
    conf, targets, _ = resolved(built, path, text)
    assert (conf, targets) == expected


def test_method_on_freshly_built_object():
    src = "class S:\n    def stampa(self): pass\n\ndef f():\n    S(1).stampa()\n"
    fi = get_parser("python").parse(src, "m.py")
    from studycode.core.index import ProjectIndex
    ix = ProjectIndex()
    ix.set_file(fi)
    call = next(c for c in fi.calls if c.name == "stampa")
    res = Resolver(ix).resolve(call)
    assert (res.confidence, [t.qualname for t in res.targets]) == (CERTAIN, ["S.stampa"])


def test_ambiguous_method_is_probable_with_all_candidates(built):
    conf, targets, _ = resolved(built, "main.py", "p.descrivi")
    assert conf == PROBABLE
    assert targets == ["Base.descrivi", "Prodotto.descrivi"]


def test_external_calls(built):
    assert resolved(built, "main.py", "print")[0] == EXTERNAL
    assert resolved(built, "negozio/prodotti.py", "json.dumps") == (EXTERNAL, [], "json.dumps")
    assert resolved(built, "negozio/carrello.py", "self.righe.append")[0] == UNKNOWN


def test_callers_include_aliases_and_modules(built):
    ix, r = built
    formatta = ix.symbol("negozio/prodotti.py::formatta")
    callers = {g["node"]["qualname"]: (g["rel"], g["confidence"]) for g in r.after(formatta)}
    assert callers == {"Carrello.totale": ("chiamata_da", CERTAIN), "Prodotto.descrivi": ("chiamata_da", CERTAIN)}
    avvia = ix.symbol("main.py::avvia")
    (group,) = r.after(avvia)
    assert group["node"]["kind"] == "module" and group["sites"][0]["line"] == 12


def test_constructor_callers_reach_init(built):
    ix, r = built
    init = ix.symbol("negozio/prodotti.py::Prodotto.__init__")
    assert [g["node"]["qualname"] for g in r.after(init)] == ["Carrello.aggiungi"]


def test_callees_grouped_and_ordered(built):
    ix, r = built
    rel = r.relations(ix.symbol("main.py::avvia"), "main.py")
    kinds = [(g["confidence"], [t["qualname"] for t in g["nodes"]] or g["label"]) for g in rel["before"]]
    assert kinds[0] == (CERTAIN, ["Carrello"])
    assert (PROBABLE, ["Base.descrivi", "Prodotto.descrivi"]) in kinds
    assert kinds[-1] == (EXTERNAL, "print")


def test_importers(built):
    _, r = built
    assert [e["node"]["path"] for e in r.importers("negozio/prodotti.py")] == \
        ["negozio/__init__.py", "negozio/carrello.py"]


def test_relations_at_cursor(built):
    _, r = built
    on_call = r.relations_at("main.py", 7, 8)           # su c.aggiungi(...)
    assert on_call["reason"] == "call" and on_call["focus"]["qualname"] == "Carrello.aggiungi"
    on_def = r.relations_at("negozio/prodotti.py", 29, 6)  # sul nome di "def formatta"
    assert on_def["reason"] == "definition" and len(on_def["after"]) == 2
    inside = r.relations_at("negozio/prodotti.py", 32, 5)  # su "return" dentro formatta
    assert inside["reason"] == "scope" and inside["focus"]["qualname"] == "formatta"
    module = r.relations_at("negozio/prodotti.py", 1, 1)
    assert module["reason"] == "module" and module["focus"]["kind"] == "module"
    ext = r.relations_at("main.py", 9, 6)                  # su print(...)
    assert ext["reason"] == "external" and ext["label"] == "print"


def test_cache_follows_index_changes(tmp_path):
    (tmp_path / "a.py").write_text("def f():\n    g()\n", encoding="utf-8")
    indexer = Indexer()
    ws = Workspace(tmp_path)
    indexer.start(ws)
    indexer.wait(10)
    r = Resolver(indexer.index)
    call = indexer.index.file("a.py").calls[0]
    assert r.resolve(call).confidence == UNKNOWN
    (tmp_path / "a.py").write_text("def f():\n    g()\n\ndef g():\n    pass\n", encoding="utf-8")
    indexer.update_file(ws, "a.py")
    call = indexer.index.file("a.py").calls[0]
    assert r.resolve(call).confidence == CERTAIN


@pytest.mark.parametrize("ann,expected", [
    ("Cane", "Cane"), ("'Cane'", "Cane"), ("Optional[Cane]", "Cane"), ("Cane | None", "Cane"),
    ("mod.Cane", "mod.Cane"), ("list[Cane]", None), ("int | str", None),
])
def test_type_from_annotation(ann, expected):
    assert _type_from_annotation(ann) == expected


def test_annotations_give_types():
    src = "class Cane:\n    def parla(self): pass\n\ndef f(animale: Cane):\n    animale.parla()\n"
    fi = get_parser("python").parse(src, "m.py")
    assert [(a.scope, a.name, a.value) for a in fi.assigns] == [("f", "animale", "Cane")]


def test_api_relations(tmp_path):
    api = Api(Settings(tmp_path / "s.json"), dialog=lambda start: str(FIXTURE))
    api.choose_folder()
    api._indexer.wait(10)
    at = api.relations_at("main.py", 7, 8)["data"]
    assert at["focus"]["qualname"] == "Carrello.aggiungi"
    by_id = api.relations("negozio/prodotti.py::formatta")["data"]
    assert len(by_id["after"]) == 2
    assert api.relations("../x.py::f")["error"] == "outside_root"
    assert api.relations("main.py::inesistente")["error"] == "not_found"


def test_opened_folder_is_the_package_itself():
    """Aprendo la cartella del pacchetto (es. .../miopacchetto) il codice importa con il
    nome completo "miopacchetto.servizi.utils", ma i moduli dell'indice si chiamano
    "servizi.utils": i collegamenti tra moduli devono funzionare lo stesso."""
    indexer = Indexer()
    indexer.start(Workspace(Path(__file__).parent / "fixtures" / "miopacchetto"))
    indexer.wait(10)
    r = Resolver(indexer.index)
    aiuto = indexer.index.symbol("servizi/utils.py::aiuto")
    (group,) = r.after(aiuto)
    assert group["node"]["path"] == "cli.py" and group["confidence"] == CERTAIN
    assert len(group["sites"]) == 2           # aiuto() e u.aiuto()
    assert [e["node"]["path"] for e in r.importers("servizi/utils.py")] == ["cli.py"]


# --- nodo ponte: A crea, B è la costante intermedia, C la usa ---------------------

def _rows(groups, key):
    out = []
    for g in groups:
        nodes = g["nodes"] if key == "nodes" else [g["node"]]
        for n in nodes:
            out.append((g["rel"], n["qualname"] or "<modulo>", n["path"]))
    return out


@pytest.mark.parametrize("folder,b_path,b_line,b_col,a,c", [
    ("py_ponte", "modulo_b.py", 4, 3, ("crea_formatter", "modulo_a.py"), ("report", "modulo_c.py")),
    ("js_ponte", "moduloB.js", 3, 16, ("creaFormatter", "moduloA.js"), ("report", "moduloC.js")),  # l'esempio
])
def test_bridge_node(folder, b_path, b_line, b_col, a, c):
    indexer = Indexer()
    indexer.start(Workspace(Path(__file__).parent / "fixtures" / folder))
    indexer.wait(10)
    r = Resolver(indexer.index)
    rel = r.relations_at(b_path, b_line, b_col)            # cursore sul nodo ponte in B
    assert rel["focus"]["path"] == b_path and rel["focus"]["kind"] == "variable"
    assert _rows(rel["before"], "nodes") == [("creata_da", a[0], a[1])]   # prima: A
    assert _rows(rel["after"], "node") == [("usata_da", c[0], c[1])]      # dopo: C
    factory = r.relations(indexer.index.symbol(f"{a[1]}::{a[0]}"), a[1])
    assert ("crea", rel["focus"]["qualname"], b_path) in _rows(factory["after"], "node")
    user = r.relations(indexer.index.symbol(f"{c[1]}::{c[0]}"), c[1])
    assert ("usa", rel["focus"]["qualname"], b_path) in _rows(user["before"], "nodes")


def test_reference_under_cursor_focuses_the_bridge():
    indexer = Indexer()
    indexer.start(Workspace(Path(__file__).parent / "fixtures" / "py_ponte"))
    indexer.wait(10)
    rel = Resolver(indexer.index).relations_at("modulo_c.py", 6, 30)  # formatta_cve dentro map(...)
    assert rel["reason"] == "reference" and rel["focus"]["qualname"] == "formatta_cve"


def test_local_names_do_not_create_links():
    src = ("from m import cb\nGLOB = 1\n"
           "def f(a, k=cb):\n    loc = GLOB\n    for i in a:\n        print(i, loc)\n"
           "    with open(a) as fh:\n        fh.read()\n    return lambda q: q\n")
    fi = get_parser("python").parse(src, "t.py")
    assert sorted((r.caller, r.text) for r in fi.refs) == [("f", "GLOB"), ("f", "cb")]
