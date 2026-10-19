"""Annotazioni dell'utente: "questa chiamata porta a quella funzione".

Servono per le chiamate che l'analisi non può risolvere da sola (dinamiche, su oggetti
di tipo sconosciuto...). Non toccano il codice: stanno in .studycode/annotazioni.json
nella cartella del progetto, così restano con il progetto e si possono versionare.
Ogni annotazione identifica la chiamata con file, funzione che la contiene e testo
(es. "getattr(obj, nome)"), più la riga: se il codice si sposta, vale la più vicina.
"""
from __future__ import annotations

import json
import time
import uuid

from .workspace import Workspace, WorkspaceError

FILE = "annotazioni.json"
MAX_ANNOTATIONS = 2000
_FIELDS = {"id": str, "path": str, "line": int, "col": int, "caller": str, "text": str,
           "target": str, "note": str, "created": str}


def _clean(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    out = {}
    for key, kind in _FIELDS.items():
        value = item.get(key, "" if kind is str else 0)
        if not isinstance(value, kind) or isinstance(value, bool):
            return None
        if kind is str and len(value) > 1000:
            return None
        out[key] = value
    if not out["id"] or not out["path"] or not out["text"] or "::" not in out["target"]:
        return None
    return out


def load(ws: Workspace) -> list[dict]:
    """Legge le annotazioni; un file rovinato o modificato a mano male viene ignorato, mai eseguito."""
    try:
        raw = ws.read_meta(FILE)
    except WorkspaceError:
        return []
    if not raw:
        return []
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return []
    items = data.get("annotazioni", []) if isinstance(data, dict) else []
    return [a for a in (_clean(i) for i in items[:MAX_ANNOTATIONS]) if a is not None]


def save(ws: Workspace, annotations: list[dict]) -> None:
    payload = {"versione": 1, "nota": "Annotazioni di StudyCode: collegamenti indicati a mano. "
                                      "Non contiene codice.", "annotazioni": annotations}
    ws.write_meta(FILE, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))


def make(path: str, line: int, col: int, caller: str, text: str, target: str, note: str = "") -> dict:
    item = {"id": uuid.uuid4().hex, "path": path, "line": int(line), "col": int(col),
            "caller": caller or "", "text": text, "target": target, "note": note or "",
            "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
    cleaned = _clean(item)
    if cleaned is None:
        raise WorkspaceError("bad_request")
    return cleaned
