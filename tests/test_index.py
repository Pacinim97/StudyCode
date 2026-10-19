import shutil
from pathlib import Path

import pytest

from studycode.api import Api
from studycode.core import index as index_mod
from studycode.core.index import Indexer, resolve_import
from studycode.core.parsers import ParserUnavailable
from studycode.core.workspace import Workspace
from studycode.settings import Settings

FIXTURE = Path(__file__).parent / "fixtures" / "py_demo"


@pytest.fixture
def demo(tmp_path):
    dst = tmp_path / "py_demo"
    shutil.copytree(FIXTURE, dst)
    return dst


@pytest.fixture
def built(demo):
    indexer = Indexer()
    indexer.start(Workspace(demo))
    indexer.wait(10)
    return indexer


def line_of(path: Path, needle: str) -> int:
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if needle in line:
            return n
    raise AssertionError(needle)


def test_status_and_ignored_folders(built):
    st = built.status()
    assert st["state"] == "done"
    assert st["files"] == 6                        # node_modules escluso
    assert built.index.file("node_modules/lib/ignorato.py") is None
    assert st["symbols"] > 0 and st["files_with_errors"] == 0


def test_relative_imports_resolve(built):
    main = built.index.file("app/main.py")
    resolved = {resolve_import(i, main) for i in main.imports}
    assert "app.servizi.saluti.saluta" in resolved
    assert "app.config" in resolved
    init = built.index.file("app/servizi/__init__.py")
    assert resolve_import(init.imports[0], init) == "app.servizi.saluti.saluta"


def test_lookup_prefers_the_imported_definition(built, demo):
    line = line_of(demo / "app/main.py", "    saluta(nome)")
    res = built.index.lookup("app/main.py", "saluta", line, 6)
    assert res["scope"]["qualname"] == "main"
    first, *rest = res["definitions"]
    assert (first["path"], first["match"]) == ("app/servizi/saluti.py", "import")
    assert any(d["path"] == "strumenti/saluta.py" and d["match"] == "name" for d in rest)
    assert res["imports"][0]["module"] == ".servizi.saluti"


def test_lookup_follows_import_alias(built, demo):
    line = line_of(demo / "app/main.py", "S(nome).stampa()")
    res = built.index.lookup("app/main.py", "S", line, 5)
    assert res["definitions"][0]["qualname"] == "Saluto"
    assert res["definitions"][0]["match"] == "import"


def test_lookup_on_the_definition_itself(built, demo):
    line = line_of(demo / "app/servizi/saluti.py", "def saluta")
    res = built.index.lookup("app/servizi/saluti.py", "saluta", line, 6)
    assert res["definitions"][0]["match"] == "here"


def test_lookup_methods_and_attributes(built, demo):
    path = demo / "app/servizi/saluti.py"
    res = built.index.lookup("app/servizi/saluti.py", "nome", line_of(path, 'f"Ciao'), 25)
    assert res["scope"]["qualname"] == "Saluto.testo"
    assert res["definitions"][0]["qualname"] == "Saluto.nome"


def test_unknown_word(built):
    res = built.index.lookup("app/main.py", "inesistente", 1, 1)
    assert res["definitions"] == [] and res["indexed"]


def test_restart_cancels_previous_run(demo):
    indexer = Indexer()
    ws = Workspace(demo)
    indexer.start(ws)
    indexer.start(ws)
    indexer.wait(10)
    assert indexer.status()["state"] == "done"
    assert indexer.status()["files"] == 6


def test_missing_parser_is_reported(demo, monkeypatch):
    def boom(ws, rel):
        raise ParserUnavailable("python: manca tree-sitter")
    monkeypatch.setattr(index_mod, "parse_file", boom)
    indexer = Indexer()
    indexer.start(Workspace(demo))
    indexer.wait(10)
    assert indexer.status()["state"] == "unavailable"


def test_api_reindexes_after_save(demo, tmp_path):
    api = Api(Settings(tmp_path / "s.json"), dialog=lambda start: str(demo))
    api.choose_folder()
    api._indexer.wait(10)
    assert api.index_status()["data"]["state"] == "done"
    assert api.lookup("app/config.py", "nuova", 1, 1)["data"]["definitions"] == []
    f = api.read_file("app/config.py")["data"]
    api.set_edit_mode(True)
    assert api.write_file("app/config.py", f["content"] + "\n\ndef nuova():\n    pass\n", f["mtime_ns"])["ok"]
    defs = api.lookup("app/config.py", "nuova", 1, 1)["data"]["definitions"]
    assert [d["qualname"] for d in defs] == ["nuova"]
    assert api.lookup("../fuori.py", "x", 1, 1)["error"] == "outside_root"
