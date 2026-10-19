import os
import sys

import pytest

from studycode.core.workspace import MAX_FILE_BYTES, Workspace, WorkspaceError


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "progetto"
    (root / "pkg").mkdir(parents=True)
    (root / "node_modules" / "lib").mkdir(parents=True)
    (root / "main.py").write_text("import pkg.util\n\npkg.util.saluta()\n", encoding="utf-8")
    (root / "pkg" / "util.py").write_text("def saluta():\n    print('ciao')\n", encoding="utf-8")
    (root / "pkg" / "Avvio.sh").write_text("#!/bin/bash\necho ok\n", encoding="utf-8")
    (root / "immagine.bin").write_bytes(b"\x89PNG\x00\x00\x01")
    (tmp_path / "segreto.txt").write_text("fuori dalla cartella", encoding="utf-8")
    return root


def test_list_root_sorted_and_ignores_noise(project):
    ws = Workspace(project)
    names = [e["name"] for e in ws.list_dir("")]
    assert names == ["pkg", "immagine.bin", "main.py"]  # cartelle prima, poi file
    assert "node_modules" not in names


def test_language_detection(project):
    ws = Workspace(project)
    langs = {e["name"]: e["language"] for e in ws.list_dir("pkg")}
    assert langs == {"Avvio.sh": "shell", "util.py": "python"}


def test_read_file(project):
    data = Workspace(project).read_file("pkg/util.py")
    assert data["content"].startswith("def saluta")
    assert data["language"] == "python"
    assert data["lines"] == 2
    assert isinstance(data["mtime_ns"], str)


@pytest.mark.parametrize("bad", ["../segreto.txt", "pkg/../../segreto.txt", "/etc/passwd", "C:/Windows/win.ini"])
def test_cannot_escape_root(project, bad):
    with pytest.raises(WorkspaceError) as err:
        Workspace(project).read_file(bad)
    assert err.value.code in ("outside_root", "not_a_file")


@pytest.mark.skipif(sys.platform == "win32", reason="i symlink richiedono privilegi su Windows")
def test_symlink_outside_is_hidden_and_unreadable(project):
    os.symlink(project.parent / "segreto.txt", project / "link.txt")
    ws = Workspace(project)
    assert "link.txt" not in [e["name"] for e in ws.list_dir("")]
    with pytest.raises(WorkspaceError):
        ws.read_file("link.txt")


def test_binary_and_large_files_refused(project):
    ws = Workspace(project)
    with pytest.raises(WorkspaceError) as err:
        ws.read_file("immagine.bin")
    assert err.value.code == "binary"
    (project / "grande.py").write_bytes(b"#" * (MAX_FILE_BYTES + 1))
    with pytest.raises(WorkspaceError) as err:
        ws.read_file("grande.py")
    assert err.value.code == "too_large"


def test_latin1_fallback(project):
    (project / "vecchio.py").write_bytes("# perché\n".encode("latin-1"))
    data = Workspace(project).read_file("vecchio.py")
    assert data["encoding"] == "latin-1" and "perché" in data["content"]


def test_write_roundtrip_and_conflict(project):
    ws = Workspace(project)
    first = ws.read_file("main.py")
    result = ws.write_file("main.py", "print('nuovo')\n", int(first["mtime_ns"]))
    assert (project / "main.py").read_text(encoding="utf-8") == "print('nuovo')\n"
    # un secondo salvataggio con il vecchio timestamp deve essere rifiutato
    os.utime(project / "main.py", ns=(1, 1))
    with pytest.raises(WorkspaceError) as err:
        ws.write_file("main.py", "x", int(result["mtime_ns"]))
    assert err.value.code == "changed_on_disk"
    assert not [p for p in project.iterdir() if p.name.startswith(".studycode-")]


def test_write_never_creates_new_files(project):
    with pytest.raises(WorkspaceError):
        Workspace(project).write_file("nuovo.py", "x", None)
    assert not (project / "nuovo.py").exists()


def test_bad_root(tmp_path):
    with pytest.raises(WorkspaceError):
        Workspace(tmp_path / "non-esiste")
