from pathlib import Path

import pytest

from studycode.core.index import Indexer
from studycode.core.parsers import get_parser
from studycode.core.resolver import CERTAIN, EXTERNAL, Resolver
from studycode.core.workspace import Workspace

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def app():
    indexer = Indexer()
    indexer.start(Workspace(FIX / "js_app"))
    indexer.wait(10)
    return indexer.index, Resolver(indexer.index)


def resolved(app, path, text):
    ix, r = app
    call = next(c for c in ix.file(path).calls if c.text == text)
    res = r.resolve(call)
    return res.confidence, [f"{t.qualname}@{t.path}" for t in res.targets], res.label


@pytest.mark.parametrize("path,text,expected", [
    ("main.js", "crea", (CERTAIN, ["creaCarrello@lib/fabbrica.js"])),         # re-export con alias
    ("main.js", "tipi.Carrello", (CERTAIN, ["Carrello@lib/tipi.js"])),        # import * as + new
    ("main.js", "k.aggiungi", (CERTAIN, ["Carrello.aggiungi@lib/tipi.js"])),  # k = new tipi.Carrello()
    ("main.js", "aiuto", (CERTAIN, ["aiuto@lib/util.js"])),                   # const {aiuto} = require()
    ("main.js", "avvio", (CERTAIN, ["default@lib/def.js"])),                  # import x from (default)
    ("main.js", "principale", (CERTAIN, ["principale@main.js"])),
    ("lib/tipi.js", "this.saluta", (CERTAIN, ["Base.saluta@lib/tipi.js"])),   # this + ereditarietà
    ("lib/tipi.js", "this.nome", (CERTAIN, ["Base.nome@lib/tipi.js"])),
    ("lib/fabbrica.js", "Carrello", (CERTAIN, ["Carrello@lib/tipi.js"])),
])
def test_js_links(app, path, text, expected):
    conf, targets, _ = resolved(app, path, text)
    assert (conf, targets) == expected


def test_js_external(app):
    assert resolved(app, "main.js", "path.join") == (EXTERNAL, [], "path.join")


def test_js_constructor_callers(app):
    ix, r = app
    ctor = ix.symbol("lib/tipi.js::Carrello.constructor")
    users = {(g["rel"], g["node"]["qualname"], g["node"]["path"]) for g in r.after(ctor)}
    assert users == {("chiamata_da", "creaCarrello", "lib/fabbrica.js"),
                     ("chiamata_da", "principale", "main.js")}


def test_js_importers(app):
    _, r = app
    assert [e["node"]["path"] for e in r.importers("lib/tipi.js")] == \
        ["lib/fabbrica.js", "lib/index.js", "main.js"]


def test_js_class_extends(app):
    ix, r = app
    base = r.relations(ix.symbol("lib/tipi.js::Base"), "lib/tipi.js")
    assert ("estesa_da", "Carrello") in {(g["rel"], g["node"]["qualname"]) for g in base["after"]}
    sub = r.relations(ix.symbol("lib/tipi.js::Carrello"), "lib/tipi.js")
    assert [("estende", "Base")] == [(g["rel"], g["nodes"][0]["qualname"]) for g in sub["before"]]


def test_js_locals_are_not_links():
    src = ("import { cb } from './m.js';\nconst G = 1;\n"
           "export function f(a, { b }, ...rest) {\n  const loc = G;\n  for (const i of a) { console.log(i, loc, b) }\n"
           "  try { x() } catch (err) { return err }\n  return rest.map(v => v + cb);\n}\n")
    fi = get_parser("javascript").parse(src, "t.js")
    assert sorted((r.caller, r.text) for r in fi.refs) == [("f", "G"), ("f", "cb")]
