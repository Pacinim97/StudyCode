"""Punti sensibili: chiamate che meritano attenzione quando si studia codice sospetto.

Non è un antivirus e non dice se un programma è malevolo: indica dove il codice esegue
altri comandi, va in rete, decodifica dati nascosti, tocca file e sistema, usa
crittografia o chiama qualcosa in modo dinamico. Per ognuno l'interfaccia mostra la
funzione che lo contiene e la sua catena Prima/Dopo, cioè da dove si arriva lì.
Si guardano solo le chiamate verso Python, Node o librerie esterne (non le funzioni
del progetto): sono quelle che fanno davvero l'azione.
"""
from __future__ import annotations

import re

from .resolver import DYNAMIC, EXTERNAL, UNKNOWN, Resolver, _site

# ordine = priorità di lettura
CATEGORIES = ("esecuzione", "dinamica", "offuscamento", "rete", "file", "crittografia")

_RULES = {
    "python": {
        "esecuzione": r"(eval|exec|execfile|compile|__import__)|importlib\.import_module|runpy\..+"
                      r"|os\.(system|popen\w*|exec\w*|spawn\w*|startfile|posix_spawn\w*)|subprocess\..+"
                      r"|pty\.spawn|ctypes\.(CDLL|WinDLL|OleDLL|PyDLL|cdll|windll|oledll|pydll|LibraryLoader)(\..+)?"
                      r"|ctypes\.(memmove|memset|string_at|cast|CFUNCTYPE|WINFUNCTYPE)|marshal\.loads?|c?[pP]ickle\.(loads?|Unpickler)|dill\.loads?"
                      r"|shelve\.open|yaml\.(load|unsafe_load|load_all)|code\.(interact|InteractiveConsole)"
                      r"|commands\..+",
        "offuscamento": r"base64\..+|codecs\.(decode|encode)|(zlib|gzip|lzma|bz2)\.decompress"
                        r"|binascii\.(unhexlify|a2b_\w+)|bytes\.fromhex|marshal\.dumps?",
        "rete": r"socket\..+|urllib\.request\..+|urllib2\..+|http\.client\..+|requests\..+|httpx\..+"
                r"|aiohttp\..+|ftplib\..+|smtplib\..+|telnetlib\..+|paramiko\..+|websockets?\..+"
                r"|ssl\.wrap_socket|xmlrpc\.client\..+",
        "file": r"open|os\.(remove|unlink|rmdir|removedirs|rename|replace|chmod|chown|kill|setuid|putenv)"
                r"|shutil\.(rmtree|move|copy\w*|chown)|tempfile\..+|_?winreg\..+",
        "crittografia": r"(cryptography|Crypto|Cryptodome|nacl)\..+|Fernet",
    },
    "javascript": {
        "esecuzione": r"eval|Function|child_process\..+|vm\..+|worker_threads\..+|shelljs\..+",
        "offuscamento": r"atob|btoa|unescape|escape|String\.fromCharCode|zlib\..+",
        "rete": r"fetch|XMLHttpRequest|WebSocket|EventSource|(http|https|net|tls|dgram|dns|http2)\..+"
                r"|axios(\..+)?|node-fetch|got(\..+)?|ws\..+",
        "file": r"(fs|fs/promises|node:fs)\.(write\w*|append\w*|unlink\w*|rm\w*|rename\w*|chmod\w*"
                r"|chown\w*|mkdir\w*|copyFile\w*|createWriteStream|symlink\w*)|process\.(kill|chdir|setuid)",
        "crittografia": r"(crypto|node:crypto|crypto-js)(\..+)?",
    },
}
_COMPILED = {lang: [(cat, re.compile(rf"(?:{rx})")) for cat, rx in rules.items()]
             for lang, rules in _RULES.items()}
MAX_ITEMS = 3000


def classify(label: str | None, language: str, confidence: str) -> str | None:
    if confidence == DYNAMIC:
        text = (label or "").strip()
        # (function(){...})() e require('x')(...) non nascondono il destinatario: non sono "dinamiche"
        if text.startswith("(") or re.match(r"require\(\s*['\"`]", text):
            return None
        return "dinamica"
    if not label or confidence not in (EXTERNAL, UNKNOWN):
        return None
    label = label.replace("node:", "") if language == "javascript" else label
    for category, rx in _COMPILED.get(language, ()):
        if rx.fullmatch(label):
            return category
    return None


def scan(resolver: Resolver) -> dict:
    """Tutti i punti sensibili del progetto, con la funzione che li contiene."""
    ix = resolver.ix
    items = []
    for fi in sorted(ix.all_files(), key=lambda f: f.path):
        for call in fi.calls:
            res = resolver.resolve(call)
            if res.targets:
                continue  # funzione del progetto: l'azione vera è più in basso nella catena
            category = classify(res.label or call.text, fi.language, res.confidence)
            if category is None:
                continue
            who = resolver.caller_of(call)
            node = resolver.module_brief(call.path) if who is None else {
                "id": who.id, "name": who.name, "qualname": who.qualname, "kind": who.kind,
                "path": who.path, "line": who.line, "name_line": who.name_line,
                "name_col": who.name_col, "signature": who.signature}
            items.append({"category": category, "label": res.label or call.text,
                          "confidence": res.confidence, "site": _site(call), "node": node})
            if len(items) >= MAX_ITEMS:
                break
    order = {c: i for i, c in enumerate(CATEGORIES)}
    items.sort(key=lambda it: (order[it["category"]], it["site"]["path"], it["site"]["line"]))
    counts = {c: 0 for c in CATEGORIES}
    for it in items:
        counts[it["category"]] += 1
    return {"categories": [{"id": c, "count": counts[c]} for c in CATEGORIES],
            "items": items, "truncated": len(items) >= MAX_ITEMS}
