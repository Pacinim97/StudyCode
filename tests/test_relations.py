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


def test_type_from_classmethod_return(built):
    # p = Prodotto.gratis("acqua"): gratis restituisce cls(...), quindi p è un Prodotto (M3.3)
    conf, targets, _ = resolved(built, "main.py", "p.descrivi")
    assert (conf, targets) == (CERTAIN, ["Prodotto.descrivi"])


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
    assert (CERTAIN, ["Prodotto.descrivi"]) in kinds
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


# --- funzioni dentro oggetti, chiamate dinamiche, decoratori, annotazioni -----------

def _built(folder):
    indexer = Indexer()
    indexer.start(Workspace(Path(__file__).parent / "fixtures" / folder))
    indexer.wait(10)
    return indexer.index, Resolver(indexer.index)


@pytest.mark.parametrize("folder,path,text,expected", [
    ("py_oggetti", "azioni.py", 'AZIONI["cve"]', (CERTAIN, ["formatta"])),
    ("py_oggetti", "azioni.py", "AZIONI[tipo]", (PROBABLE, ["AZIONI.vuoto", "formatta", "maiuscolo"])),
    ("py_oggetti", "azioni.py", "getattr(obj, nome)", ("dynamic", [])),
    ("js_oggetti", "main.js", "api.formatta", (CERTAIN, ["formatta"])),
    ("js_oggetti", "main.js", "api.maiuscolo", (CERTAIN, ["api.maiuscolo"])),
    ("js_oggetti", "main.js", "api['log']", (CERTAIN, ["api.log"])),
    ("js_oggetti", "main.js", "api[k]", (PROBABLE, ["api.maiuscolo", "api.log", "formatta"])),
])
def test_functions_inside_objects(folder, path, text, expected):
    ix, r = _built(folder)
    call = next(c for c in ix.file(path).calls if c.text == text)
    res = r.resolve(call)
    assert (res.confidence, [t.qualname for t in res.targets]) == expected


def test_member_function_users():
    ix, r = _built("py_oggetti")
    users = {(g["rel"], g["node"]["qualname"], g["confidence"]) for g in r.after(ix.symbol("formati.py::formatta"))}
    assert ("chiamata_da", "esegui_cve", CERTAIN) in users        # AZIONI["cve"](...)
    assert ("chiamata_da", "esegui", PROBABLE) in users           # AZIONI[tipo](...)
    assert ("usata_da", "AZIONI", CERTAIN) in users               # sta nel dizionario


def test_decorators():
    ix, r = _built("py_oggetti")
    spec = r.relations(ix.symbol("formati.py::speciale"), "formati.py")
    assert ("decorata_da", "registra") in {(g["rel"], g["nodes"][0]["qualname"]) for g in spec["before"] if g["nodes"]}
    reg = r.relations(ix.symbol("formati.py::registra"), "formati.py")
    assert [(g["rel"], g["node"]["qualname"]) for g in reg["after"]] == [("decora", "speciale")]


def test_annotations_roundtrip(tmp_path):
    import shutil
    from studycode.api import Api
    from studycode.settings import Settings
    proj = tmp_path / "p"
    shutil.copytree(Path(__file__).parent / "fixtures" / "py_oggetti", proj)
    api = Api(Settings(tmp_path / "s.json"), dialog=lambda start: str(proj))
    api.choose_folder()
    api._indexer.wait(10)
    at = api.relations_at("azioni.py", 15, 12)["data"]            # getattr(obj, nome)()
    assert at["reason"] == "external" and at["confidence"] == "dynamic"
    site = at["site"]
    args = ("azioni.py", site["line"], site["col"], site["caller"], site["text"], "formati.py::maiuscolo")
    assert api.annotate(*args)["error"] == "read_only"              # solo in modalità modifica
    api.set_edit_mode(True)
    item = api.annotate(*args, "scelta dal menu")["data"]
    saved = (proj / ".studycode" / "annotazioni.json").read_text(encoding="utf-8")
    assert "formati.py::maiuscolo" in saved and "def " not in saved
    after = api.relations("formati.py::maiuscolo")["data"]["after"]
    assert ("chiamata_da", "dinamico", "annotated") in {(g["rel"], g["node"]["qualname"], g["confidence"]) for g in after}
    # riaprendo la cartella l'annotazione c'è ancora
    api.choose_folder()
    api._indexer.wait(10)
    assert [a["id"] for a in api.annotations()["data"]] == [item["id"]]
    api.set_edit_mode(True)
    assert api.remove_annotation(item["id"])["ok"]
    assert api.annotations()["data"] == []
    assert api.annotate("azioni.py", 1, 1, "", "x", "formati.py::non_esiste")["error"] == "not_found"
    assert ".studycode" not in [e["name"] for e in api.list_dir("")["data"]]   # nascosta nell'albero


def test_search_symbols(tmp_path):
    from studycode.api import Api
    from studycode.settings import Settings
    api = Api(Settings(tmp_path / "s.json"), dialog=lambda s: str(Path(__file__).parent / "fixtures" / "py_oggetti"))
    api.choose_folder()
    api._indexer.wait(10)
    names = [s["qualname"] for s in api.search_symbols("form")["data"]]
    assert names[0] == "formatta"


def test_broken_annotation_file_is_ignored(tmp_path):
    from studycode.core import annotations as ann_store
    (tmp_path / ".studycode").mkdir()
    (tmp_path / ".studycode" / "annotazioni.json").write_text('{"annotazioni": [{"id": 1}, "x"]}', encoding="utf-8")
    assert ann_store.load(Workspace(tmp_path)) == []
    (tmp_path / ".studycode" / "annotazioni.json").write_text("non è json", encoding="utf-8")
    assert ann_store.load(Workspace(tmp_path)) == []


# --- M3.3: tipi dedotti da ciò che le funzioni restituiscono -------------------------

@pytest.mark.parametrize("folder,path,text,expected", [
    ("py_tipi", "uso.py", "a.totale", (CERTAIN, ["Carrello.totale"])),      # -> "Carrello" vince su return ignoto
    ("py_tipi", "uso.py", "b.totale", (CERTAIN, ["Carrello.totale"])),      # c = Carrello(); return c
    ("py_tipi", "uso.py", "c.totale", (CERTAIN, ["Carrello.totale"])),      # return crea_carrello()
    ("py_tipi", "uso.py", "d.totale", (CERTAIN, ["Carrello.totale"])),      # classmethod: return cls()
    ("py_tipi", "uso.py", "e.totale", (CERTAIN, ["Carrello.totale"])),      # Carrello().aggiungi(): return self
    ("py_tipi", "uso.py", "crea_carrello().aggiungi(2).totale", (CERTAIN, ["Carrello.totale"])),
    ("py_tipi", "uso.py", "f.totale", (PROBABLE, ["Carrello.totale"])),     # Ordine oppure Carrello
    ("py_tipi", "uso.py", "g.conferma", (CERTAIN, ["Ordine.conferma"])),    # lambda: Ordine()
    ("py_tipi", "uso.py", "g.carrello.totale", (CERTAIN, ["Carrello.totale"])),  # self.carrello = Carrello()
    ("py_tipi", "modelli.py", "self.carrello.totale", (CERTAIN, ["Carrello.totale"])),
    ("js_tipi", "uso.js", "a.totale", (CERTAIN, ["Carrello.totale"])),      # return new Carrello()
    ("js_tipi", "uso.js", "b.conferma", (CERTAIN, ["Ordine.conferma"])),    # () => new Ordine()
    ("js_tipi", "uso.js", "c.totale", (CERTAIN, ["Carrello.totale"])),      # @returns {Carrello}
    ("js_tipi", "uso.js", "d.totale", (CERTAIN, ["Carrello.totale"])),      # static vuoto()
    ("js_tipi", "uso.js", "e.totale", (CERTAIN, ["Carrello.totale"])),      # new Carrello().aggiungi(): return this
    ("js_tipi", "uso.js", "crea().aggiungi(2).totale", (CERTAIN, ["Carrello.totale"])),
    ("js_tipi", "uso.js", "b.carrello.totale", (CERTAIN, ["Carrello.totale"])),  # this.carrello = new Carrello()
    ("js_tipi", "modelli.js", "this.carrello.totale", (CERTAIN, ["Carrello.totale"])),
])
def test_inferred_types(folder, path, text, expected):
    ix, r = _built(folder)
    call = next(c for c in ix.file(path).calls if c.text == text)
    res = r.resolve(call)
    assert (res.confidence, [t.qualname for t in res.targets]) == expected


def test_recursive_returns_do_not_loop(tmp_path):
    (tmp_path / "r.py").write_text("def a():\n    return b()\n\ndef b():\n    return a()\n\n"
                                   "def c():\n    x = a()\n    x.m()\n", encoding="utf-8")
    indexer = Indexer()
    indexer.start(Workspace(tmp_path))
    indexer.wait(10)
    r = Resolver(indexer.index)
    call = next(c for c in indexer.index.file("r.py").calls if c.text == "x.m")
    assert r.resolve(call).confidence in (UNKNOWN, PROBABLE)


# --- modalità analisi e punti sensibili ------------------------------------------------

def test_sensitive_points_python_and_js():
    from studycode.core import sensitive
    _, r = _built("py_sensibili")
    out = sensitive.scan(r)
    found = {(it["category"], it["label"], it["node"]["qualname"]) for it in out["items"]}
    assert found == {
        ("esecuzione", "subprocess.run", "esegui"), ("esecuzione", "exec", "avvia"),
        ("esecuzione", "os.system", "avvia"), ("dinamica", 'getattr(os, "remove")', "avvia"),
        ("offuscamento", "base64.b64decode", "decodifica"), ("rete", "urllib.request.urlopen", "scarica"),
        ("rete", "socket.socket", "avvia"), ("file", "open", "avvia")}
    assert out["items"][0]["category"] == "esecuzione"              # prima le categorie più gravi
    _, rj = _built("js_sensibili")
    js = {(it["category"], it["label"]) for it in sensitive.scan(rj)["items"]}
    assert js == {("esecuzione", "child_process.exec"), ("esecuzione", "eval"), ("offuscamento", "atob"),
                  ("rete", "fetch"), ("file", "fs.writeFileSync")}
    _, rd = _built("py_demo")
    assert sensitive.scan(rd)["items"] == []                         # progetto innocuo: niente


@pytest.mark.parametrize("label,lang,expected", [
    ("ctypes.POINTER", "python", None), ("ctypes.CDLL", "python", "esecuzione"),
    ("(function(t){t[0]=1})", "javascript", None), ("require('x')", "javascript", None),
    ("node:fs/promises.rm", "javascript", "file"), ("os.path.join", "python", None),
])
def test_sensitive_rules(label, lang, expected):
    from studycode.core.sensitive import classify
    conf = "dynamic" if label.startswith(("(", "require")) else "external"
    assert classify(label, lang, conf) == expected


def test_analysis_mode_blocks_every_write(tmp_path):
    import shutil
    from studycode.api import Api
    from studycode.settings import Settings
    proj = tmp_path / "p"
    shutil.copytree(Path(__file__).parent / "fixtures" / "py_sensibili", proj)
    api = Api(Settings(tmp_path / "s.json"), dialog=lambda start: str(proj))
    api.choose_folder()
    api._indexer.wait(10)
    api.set_edit_mode(True)
    assert api.set_analysis_mode(True)["data"] is True
    original = (proj / "agente.py").read_bytes()
    f = api.read_file("agente.py")["data"]
    assert api.set_edit_mode(True)["error"] == "analysis_mode"
    assert api.write_file("agente.py", "x = 1\n", f["mtime_ns"])["error"] == "analysis_mode"
    assert api.annotate("agente.py", 26, 5, "avvia", 'getattr(os, "remove")', "agente.py::innocua")["error"] == "analysis_mode"
    assert (proj / "agente.py").read_bytes() == original and not (proj / ".studycode").exists()
    assert api.save_settings({"analysis_mode": False})["data"]["analysis_mode"] is True  # non si spegne di nascosto
    assert len(api.sensitive_points()["data"]["items"]) == 8          # l'analisi funziona
    api2 = Api(Settings(tmp_path / "s.json"))                         # resta attiva al riavvio
    assert api2.get_settings()["data"]["analysis_mode"] is True
    api.set_analysis_mode(False)
    assert api.set_edit_mode(True)["ok"]


def test_minified_files_are_not_indexed(tmp_path):
    (tmp_path / "app.js").write_text("export function a() { return 1; }\n", encoding="utf-8")
    (tmp_path / "lib.min.js").write_text("function b(){return 2}\n", encoding="utf-8")
    (tmp_path / "bundle.js").write_text("var x=" + "1+" * 2000 + "1;\n", encoding="utf-8")
    indexer = Indexer()
    indexer.start(Workspace(tmp_path))
    indexer.wait(10)
    assert sorted(f.path for f in indexer.index.all_files()) == ["app.js"]
