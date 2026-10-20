"""Vista di flusso (M3.5): ordine dei passi, corsie per pacchetto, rami, ripetizioni."""
from pathlib import Path

import pytest

from studycode.core.flow import Flow
from studycode.core.index import Indexer
from studycode.core.resolver import Resolver
from studycode.core.workspace import Workspace

FIX = Path(__file__).parent / "fixtures"


def _flow(name):
    ws = Workspace(FIX / name)
    ix = Indexer()
    ix.start(ws)
    ix.wait(10)
    return ix.index, Flow(Resolver(ix.index), lambda p: (ws.read_source(p) or (None,))[0])


def _rows(out):
    rows = []
    for st in out["steps"]:
        flags = [k for k in ("repeat", "recursive", "use", "more") if st.get(k)]
        rows.append((st["depth"], st["lane"], st["node"]["qualname"] if st["node"] else st["label"],
                     tuple(st["ctx"]), tuple(flags)))
    return rows


def test_flow_crosses_packages_in_execution_order():
    ix, f = _flow("py_flusso")
    out = f.trace(ix.symbol("main.py::main"), "main.py", depth=5)
    assert _rows(out) == [
        (0, "", "main", (), ()),
        (1, "pkgA", "verifica_os", (), ()),
        (2, "pkgA", "_leggi_versione", (), ()),
        (1, "pkgB", "carica", (), ()),
        (1, "pkgB", "cerca", (), ()),
        (2, "pkgB", "confronta", ("loop",), ()),           # dentro la list comprehension
        (1, "pkgB", "calcola", (), ()),
        (1, "pkgC", "scan", (), ()),
        (2, "pkgC", "Esecutore", (), ()),                  # classe -> __init__
        (2, "pkgC", "Esecutore.run", (), ()),              # tipo dedotto da e = Esecutore()
        (3, "pkgC", "Esecutore.run", ("if",), ("recursive",)),
        (1, "pkgA", "verifica", ("if",), ()),
        (2, "pkgC", "scan", (), ("repeat",)),              # già espansa sopra
        (1, "pkgB", "calcola", ("loop",), ("repeat",)),
        (1, "pkgB", "calcola", ("try",), ("repeat",)),     # argomento: prima di report
        (1, "pkgC", "report", ("try",), ()),
        (1, "pkgC", "registra_errore", ("except",), ()),
        (1, "pkgA", "verifica_os", (), ("repeat",)),
    ]
    assert [l["id"] for l in out["lanes"]] == ["", "pkgA", "pkgB", "pkgC"]
    moves = {(t["from"], t["to"]): t["count"] for t in out["transitions"]}
    assert moves[("pkgB", "pkgC")] == 2 and moves[("pkgC", "pkgA")] == 2


def test_flow_depth_limit_and_modules():
    ix, f = _flow("py_flusso")
    out = f.trace(ix.symbol("main.py::main"), "main.py", group="module", depth=1)
    assert max(st["depth"] for st in out["steps"]) == 1
    first = out["steps"][1]
    assert first["lane"] == "pkgA/sistema.py" and first["more"] is True   # c'è altro sotto
    assert out["steps"][2]["more"] is False                               # carica non chiama nulla


def test_flow_entries():
    ix, f = _flow("py_flusso")
    entries = [(e["why"], e["node"]["path"], e["node"]["qualname"]) for e in f.entries()]
    assert entries[0] == ("main", "main.py", "main")
    assert ("script", "main.py", "") in entries
    assert not any(q == "Esecutore.run" for _, _, q in entries)          # la chiama scan


def test_flow_module_entry_and_bridge_node():
    ix, f = _flow("py_flusso")
    out = f.trace(None, "main.py")
    assert out["steps"][0]["node"]["kind"] == "module"
    assert [r[2] for r in _rows(out)][1:3] == ["main", "verifica_os"]
    ix, f = _flow("js_ponte")
    out = f.trace(ix.symbol("moduloC.js::report"), "moduloC.js", group="module")
    step = out["steps"][1]
    assert (step["node"]["qualname"], step["lane"], step["use"]) == ("formattaCVE", "moduloB.js", True)
    assert step["made_by"]["id"] == "moduloA.js::creaFormatter"          # il nodo ponte


def test_flow_nested_calls_run_arguments_first():
    ix, f = _flow("py_sensibili")
    out = f.trace(ix.symbol("agente.py::avvia"), "agente.py")
    names = [st["node"]["qualname"] for st in out["steps"][1:3]]
    assert names == ["scarica", "decodifica"]                            # decodifica(scarica(...))


def test_flow_api(tmp_path):
    from studycode.api import Api
    from studycode.settings import Settings
    api = Api(Settings(tmp_path / "s.json"), dialog=lambda start: str(FIX / "py_flusso"))
    api.choose_folder()
    api._indexer.wait(10)
    assert api.flow_entries()["data"][0]["node"]["qualname"] == "main"
    out = api.flow("main.py::main", "package", 2)["data"]
    assert len(out["steps"]) > 10 and out["depth"] == 2
    assert api.flow("main.py::", "module")["ok"]
    assert api.flow("main.py::nessuna")["error"] == "not_found"
    assert api.flow("../x.py::a")["ok"] is False
    assert api.flow("main.py::main", "cartelle")["error"] == "bad_request"
