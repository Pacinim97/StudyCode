# CodeMap

Esploratore di codice locale per studiare un progetto: il codice al centro,
la struttura del progetto di lato e, dalla milestone M3, le relazioni tra le
funzioni anche tra moduli diversi. Funziona offline, non usa la rete e non
richiede privilegi di amministratore.

Stato: **M2** (indice dei simboli Python, definizioni del nome sotto il cursore,
salto alla definizione e ritorno). Base: M1 (cartella, albero, codice, lettura/modifica).

## Avvio su Windows 11

Serve Python 3.12 (consigliato) o 3.13, installato da python.org con
"Add python.exe to PATH" selezionato.

Doppio clic su `avvia.bat`. La prima volta crea l'ambiente `.venv` e installa
le dipendenze (serve internet solo questa volta); dalle volte successive parte
subito. Quando una nuova milestone aggiunge dipendenze, `avvia.bat` se ne accorge
e le installa da solo.

A mano, da terminale nella cartella del progetto:

```bat
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m codemap
```

`python -m codemap --debug` apre anche gli strumenti di sviluppo del browser
integrato, utile per vedere gli errori dell'interfaccia.

## Cosa fa la M1

- **Apri cartella**: scegli la cartella del progetto; l'app ricorda l'ultima.
- **Albero**: cartelle e file, caricati quando li espandi. Sono nascoste le
  cartelle che non servono a studiare il codice (`.git`, `node_modules`,
  `__pycache__`, `.venv`, `target`…).
- **Codice**: editor Monaco (lo stesso di VS Code) con evidenziazione per
  Python, Bash, Rust, JavaScript/Node, TypeScript, Java e altri formati.
- **Lettura / Modifica**: si parte sempre in sola lettura. In Modifica,
  `Ctrl+S` salva. Se cambi file o torni in lettura con modifiche non salvate,
  l'app chiede se salvarle o scartarle. Se un altro programma ha cambiato il
  file nel frattempo, il salvataggio viene rifiutato per non sovrascriverlo.
- **Pannelli**: albero e relazioni si ridimensionano trascinando il bordo (o
  con le frecce da tastiera sul bordo selezionato) e si nascondono con i
  pulsanti in alto. Dal menu ⚙ si sceglie albero a destra o a sinistra, tema
  (sistema, chiaro, scuro) e lingua (italiano, inglese). Tutto viene ricordato.
## Cosa aggiunge la M2

- **Indice dei simboli Python**: all'apertura della cartella l'app analizza in
  background tutti i file `.py` con tree-sitter. La barra di stato mostra
  l'avanzamento e poi il totale di file e simboli. Dopo ogni salvataggio il
  file viene rianalizzato.
- **Cosa entra nell'indice**: classi, funzioni, metodi (anche annidati) con
  firma, docstring e decoratori; variabili di modulo e attributi di classe;
  attributi assegnati come `self.x` nei metodi; tutti gli import (anche
  relativi e con alias); tutte le chiamate, con la funzione che le contiene.
  Le variabili locali delle funzioni non entrano.
- **Pannello Relazioni**: per il nome sotto il cursore mostra in quale funzione
  o classe ti trovi, da dove è importato e dove è definito. Ogni definizione
  ha un'etichetta che dice quanto è affidabile il collegamento:
  - *è questa*: il cursore è sulla definizione stessa;
  - *importata*: la definizione sta nel modulo da cui il file la importa;
  - *stesso file*: definita nello stesso file;
  - *stesso nome*: solo un omonimo altrove, da verificare.
- **Salti**: clic su una definizione oppure `F12` per andarci; `Alt+←` o il
  pulsante *Indietro* per tornare dov'eri.

Per vedere cosa ha capito l'indice senza aprire l'app:

```bat
.venv\Scripts\python -m codemap.core.index C:\percorso\progetto --file app\main.py
```

Prestazioni misurate: 10.000 righe in circa 0,15 secondi, 300.000 righe in
circa 5 secondi con meno di 50 MB di memoria.

Limiti noti (si affinano nelle prossime patch): `self.metodo()` e
`oggetto.metodo()` vengono collegati per nome, senza conoscere il tipo
dell'oggetto; nomi che arrivano da Python o da librerie esterne non hanno
definizioni nel progetto.

## Sicurezza

- L'app legge solo dentro la cartella scelta: percorsi con `..`, percorsi
  assoluti e collegamenti simbolici che puntano fuori vengono rifiutati.
- La sola lettura è applicata anche nel backend Python, non solo
  nell'interfaccia.
- Le scritture sono atomiche (file temporaneo e poi sostituzione) e non
  possono creare file nuovi.
- File binari e file oltre i 2 MB non vengono aperti.
- Nessuna risorsa esterna: Monaco e i font sono inclusi in `codemap/ui/vendor`,
  e la pagina ha una Content-Security-Policy che blocca la rete.
- Le impostazioni stanno in `%APPDATA%\CodeMap\settings.json`.

## Test

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

Controllo dell'interfaccia in un browser senza finestra, con il backend vero
(facoltativo):

```bat
.venv\Scripts\python -m playwright install chromium
.venv\Scripts\python tests\ui_smoke.py
```

## Struttura

```
codemap/
├─ app.py            avvio della finestra (pywebview)
├─ api.py            funzioni chiamate dall'interfaccia
├─ settings.py       impostazioni utente
├─ core/
│  ├─ workspace.py   lettura e scrittura sicure dentro la cartella
│  ├─ model.py       simboli, import, chiamate
│  ├─ index.py       indice di progetto, ricerca, indicizzazione in background
│  └─ parsers/       un parser per linguaggio (python.py; gli altri con la M4)
└─ ui/               index.html, app.css, app.js, i18n.js, vendor/
tests/               pytest + controllo interfaccia + fixtures/py_demo
```

## Piano

| Milestone | Contenuto |
|---|---|
| M1 ✓ | cartella, albero, codice, lettura/modifica, temi, IT/EN |
| M2 ✓ | parser e indice dei simboli per Python (tree-sitter), salto alla definizione |
| V1.1 | funzioni e classi dentro l'albero |
| M3 | pannello Relazioni per Python: chiamanti e chiamati, salto al codice |
| M4 | relazioni per Bash, JS/Node, Rust, Java |
| M5 | stampa ed export PDF, `.exe` e installer |
| V3 | integrazioni esterne; terminale integrato (xterm.js + pywinpty), pannello facoltativo spento di default |

## Licenze

CodeMap: MIT (vedi `LICENSE`). tree-sitter e tree-sitter-python: MIT.
Monaco Editor: MIT
(`codemap/ui/vendor/monaco/LICENSE`). IBM Plex: SIL Open Font License
(`codemap/ui/vendor/fonts/OFL-LICENSE`).
