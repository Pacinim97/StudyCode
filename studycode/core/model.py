"""Strutture dati dell'indice: simboli, import e chiamate di un file.

Convenzioni sulle posizioni: righe e colonne partono da 1 e le colonne sono
contate come le conta l'editor (unità UTF-16), così l'interfaccia può usarle
direttamente per evidenziare e saltare al codice.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Tipi di simbolo
CLASS = "class"
FUNCTION = "function"
METHOD = "method"
VARIABLE = "variable"     # variabile a livello di modulo
ATTRIBUTE = "attribute"   # attributo di classe o self.x assegnato in un metodo


@dataclass
class Symbol:
    id: str               # "<percorso>::<qualname>", unico nel progetto
    name: str
    qualname: str         # es. "Classe.metodo.interna"
    kind: str
    path: str
    line: int             # inizio della definizione completa
    col: int
    end_line: int
    end_col: int
    name_line: int        # posizione del solo nome (per evidenziarlo)
    name_col: int
    parent: str = ""      # qualname del contenitore; "" = modulo
    signature: str | None = None
    doc: str | None = None
    params: list[str] = field(default_factory=list)
    decorators: list[str] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)
    is_async: bool = False
    # cosa restituisce (per dedurre i tipi): "ann:Carrello" (annotazione / JSDoc),
    # "call:Carrello" (return Carrello(...) / new Carrello()), "self" (return self/this),
    # "var:c" (return c, con c di tipo noto)
    returns: list[str] = field(default_factory=list)

    def contains(self, line: int, col: int) -> bool:
        if (line, col) < (self.line, self.col):
            return False
        return (line, col) <= (self.end_line, self.end_col)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Import:
    path: str
    line: int
    col: int
    kind: str             # "import" | "from"
    module: str           # "os", "pkg.util", ".util", "."
    name: str | None      # nome importato (solo per "from"); "*" per import *
    bound: str            # nome che l'import crea nel file
    scope: str = ""       # qualname dove compare l'import; "" = modulo

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Call:
    path: str
    line: int
    col: int
    end_col: int
    text: str             # espressione chiamata, es. "os.path.join"
    name: str | None      # ultimo nome, es. "join"; None se non è un nome (es. f()())
    receiver: str | None  # parte prima dell'ultimo punto, es. "os.path"
    caller: str = ""      # qualname della funzione/classe/variabile che contiene la chiamata
    kind: str = "call"    # "call" = chiamata f(...); "ref" = uso per riferimento (es. map(f, lista))

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Assign:
    """Indizio sul tipo di una variabile: `c = Carrello()` oppure `animale: Cane`."""
    path: str
    line: int
    scope: str            # qualname della funzione; "" = modulo
    name: str             # nome della variabile
    value: str            # espressione chiamata ("Carrello") o annotazione ("Cane")
    kind: str             # "call" | "annotation" | "member" (oggetti) | "attr" (self.x = Classe())

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FileIndex:
    path: str
    language: str
    module: str | None = None          # nome del modulo (Python), es. "pkg.util"
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    refs: list[Call] = field(default_factory=list)      # usi per riferimento (kind="ref")
    assigns: list[Assign] = field(default_factory=list)
    errors: int = 0                   # parti di codice che il parser non ha capito
    lines: int = 0
    mtime_ns: int = 0
    size: int = 0

    def summary(self) -> dict:
        return {
            "path": self.path, "language": self.language, "module": self.module,
            "symbols": len(self.symbols), "imports": len(self.imports),
            "calls": len(self.calls), "refs": len(self.refs), "errors": self.errors, "lines": self.lines,
        }
