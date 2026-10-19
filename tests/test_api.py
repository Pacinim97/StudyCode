import json

from studycode.api import Api
from studycode.settings import DEFAULTS, Settings, clean


def make_api(tmp_path, folder=None):
    settings = Settings(tmp_path / "conf" / "settings.json")
    return Api(settings, dialog=lambda start: str(folder) if folder else None), settings


def test_read_only_by_default(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    (proj / "a.py").write_text("x = 1\n", encoding="utf-8")
    api, _ = make_api(tmp_path, proj)
    assert api.choose_folder()["ok"]
    f = api.read_file("a.py")["data"]
    refused = api.write_file("a.py", "x = 2\n", f["mtime_ns"])
    assert refused == {"ok": False, "error": "read_only", "detail": ""}
    api.set_edit_mode(True)
    assert api.write_file("a.py", "x = 2\n", f["mtime_ns"])["ok"]
    assert (proj / "a.py").read_text(encoding="utf-8") == "x = 2\n"


def test_new_folder_resets_edit_mode(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    api, _ = make_api(tmp_path, proj)
    api.choose_folder()
    api.set_edit_mode(True)
    api.choose_folder()
    assert api.write_file("a.py", "x")["error"] == "read_only"


def test_errors_are_envelopes(tmp_path):
    api, _ = make_api(tmp_path)
    assert api.list_dir("")["error"] == "no_folder"
    assert api.choose_folder() == {"ok": True, "data": None}  # annullato


def test_last_folder_remembered(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    api, settings = make_api(tmp_path, proj)
    api.choose_folder()
    saved = json.loads(settings.path.read_text(encoding="utf-8"))
    assert saved["last_folder"] == str(proj.resolve())
    api2, _ = make_api(tmp_path)
    assert api2.open_last_folder()["data"]["name"] == "p"


def test_settings_are_validated():
    cleaned = clean({"theme": "rosa", "lang": "en", "tree_width": 99999, "hack": 1,
                     "show_tree": "yes", "font_size": True})
    assert cleaned["theme"] == DEFAULTS["theme"]
    assert cleaned["lang"] == "en"
    assert cleaned["tree_width"] == 900
    assert "hack" not in cleaned
    assert cleaned["show_tree"] is True and cleaned["font_size"] == DEFAULTS["font_size"]
