"""Controllo dell'installazione (--check), usato anche per verificare l'.exe."""
import studycode
from studycode.app import main, self_check


def test_self_check_finds_ui_and_parsers():
    problems = [p for p in self_check() if not p.startswith("pywebview")]  # pywebview: non nei test
    assert problems == []


def test_check_writes_report(tmp_path, monkeypatch):
    import studycode.app as app
    monkeypatch.setattr(app, "self_check", lambda: [])
    out = tmp_path / "check.txt"
    try:
        main(["--check", str(out)])
    except SystemExit as exc:
        assert exc.code == 0
    assert out.read_text(encoding="utf-8") == f"StudyCode {studycode.__version__}: ok\n"
