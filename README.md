# StudyCode

Esploratore di codice locale per studiare un progetto: il codice al centro,
la struttura del progetto di lato e, sotto, le relazioni tra le funzioni anche
tra moduli diversi. Funziona offline, non usa la rete e non richiede privilegi
di amministratore.

Stato: **M3** (chi chiama una funzione e cosa chiama lei, catena dei chiamanti,
evidenziazione nel codice e nell'albero). Base: M1 (cartella, albero, codice,
lettura/modifica) e M2 (indice dei simboli Python, salto alla definizione).

La cartella del progetto contiene `avvia.bat`, `README.md`, `requirements.txt`,
`tests\` e la sottocartella `studycode\`, che è il programma vero e proprio
(Python la cerca per nome quando parte con `python -m studycode`).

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
.venv\Scripts\python -m studycode
```

`python -m studycode --debug` apre anche gli strumenti di sviluppo del browser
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
- **Scheda Definizioni** del pannello Relazioni: per il nome sotto il cursore
  mostra in quale funzione o classe ti trovi, da dove è importato e dove è definito. Ogni definizione
  ha un'etichetta che dice quanto è affidabile il collegamento:
  - *è questa*: il cursore è sulla definizione stessa;
  - *importata*: la definizione sta nel modulo da cui il file la importa;
  - *stesso file*: definita nello stesso file;
  - *stesso nome*: solo un omonimo altrove, da verificare.
- **Salti**: clic su una definizione oppure `F12` per andarci; `Alt+←` o il
  pulsante *Indietro* per tornare dov'eri.

Per vedere cosa ha capito l'indice senza aprire l'app:

```bat
.venv\Scripts\python -m studycode.core.index C:\percorso\progetto --file app\main.py
```

Prestazioni misurate: 10.000 righe in circa 0,15 secondi, 300.000 righe in
circa 5 secondi con meno di 50 MB di memoria.

## Cosa aggiunge la M3

- **Scheda Collegamenti** del pannello Relazioni. Al centro c'è una funzione,
  scelta così: se il cursore è sul nome di una definizione, quella; se è su una
  chiamata, la funzione chiamata; altrimenti la funzione in cui ti trovi (o il
  codice del modulo). Sotto:
  - **← Chi la chiama**: le funzioni che la chiamano, in qualsiasi modulo.
    Il triangolo ▸ apre chi chiama a sua volta, e così via: è la catena degli
    effetti di una modifica. Le ricorsioni vengono segnalate e non si ripetono.
  - **Cosa chiama →**: le funzioni, i metodi e le classi che usa, con quante
    volte; in fondo quelle di Python o di librerie esterne.
  - Per un modulo: **Importato da** (quali file lo importano) e cosa chiama il
    suo codice di primo livello.
- **Clic** su una riga: a sinistra porta alla chiamata, a destra alla
  definizione. `Alt+←` torna indietro.
- **Evidenziazione**: nel codice aperto sono sottolineati la funzione e i punti
  in cui viene chiamata; nell'albero le cartelle e i file collegati hanno ←
  (contengono chiamanti) e → (contengono funzioni chiamate).
- **Blocca**: tiene il pannello fermo su una funzione mentre giri nel codice.
- **Affidabilità** di ogni collegamento:
  - *certo*: lo dice il codice. Import (anche relativi, con alias o ripassati
    da un `__init__.py`), funzioni dello stesso file o annidate,
    `self.metodo()` e `cls(...)` nella classe o nelle classi base, `super()`,
    `modulo.funzione()`, `Classe.metodo()`, `Classe(...).metodo()`, e variabili
    di cui si conosce il tipo: `c = Carrello()` oppure `animale: Cane`;
  - *probabile*: solo il nome coincide, per esempio `oggetto.metodo()` quando il
    tipo di `oggetto` non si ricava dal codice. Vengono mostrati tutti i
    candidati e si sceglie quale guardare;
  - *esterna*: viene da Python o da una libreria fuori dal progetto;
  - *sconosciuta*: non trovata (per esempio `self.lista.append(...)`).

Prestazioni misurate sulla libreria standard di Python (300.000 righe, 56.000
chiamate): tutte le chiamate risolte in circa 1 secondo, ogni aggiornamento del
pannello in 2–40 millisecondi.

## Sicurezza

- L'app legge solo dentro la cartella scelta: percorsi con `..`, percorsi
  assoluti e collegamenti simbolici che puntano fuori vengono rifiutati.
- La sola lettura è applicata anche nel backend Python, non solo
  nell'interfaccia.
- Le scritture sono atomiche (file temporaneo e poi sostituzione) e non
  possono creare file nuovi.
- File binari e file oltre i 2 MB non vengono aperti.
- Nessuna risorsa esterna: Monaco e i font sono inclusi in `studycode/ui/vendor`,
  e la pagina ha una Content-Security-Policy che blocca la rete.
- Le impostazioni stanno in `%APPDATA%\StudyCode\settings.json` (alla prima
  apertura vengono recuperate quelle salvate dalle versioni chiamate CodeMap).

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
studycode/
├─ app.py            avvio della finestra (pywebview)
├─ api.py            funzioni chiamate dall'interfaccia
├─ settings.py       impostazioni utente
├─ core/
│  ├─ workspace.py   lettura e scrittura sicure dentro la cartella
│  ├─ model.py       simboli, import, chiamate
│  ├─ index.py       indice di progetto, ricerca, indicizzazione in background
│  ├─ resolver.py    collega le chiamate alle definizioni (chi chiama, cosa chiama)
│  └─ parsers/       un parser per linguaggio (python.py; gli altri con la M4)
└─ ui/               index.html, app.css, app.js, i18n.js, vendor/
tests/               pytest + controllo interfaccia + fixtures/ (py_demo, py_rel)
```

## Piano

| Milestone | Contenuto |
|---|---|
| M1 ✓ | cartella, albero, codice, lettura/modifica, temi, IT/EN |
| M2 ✓ | parser e indice dei simboli per Python (tree-sitter), salto alla definizione |
| M3 ✓ | collegamenti per Python: chi chiama e cosa chiama, catena dei chiamanti |
| V1.1 | funzioni e classi dentro l'albero |
| M4 | relazioni per Bash, JS/Node, Rust, Java |
| M5 | stampa ed export PDF, `.exe` e installer |
| V3 | integrazioni esterne; terminale integrato (xterm.js + pywinpty), pannello facoltativo spento di default |

## Licenze

StudyCode: MIT (vedi `LICENSE`). tree-sitter e tree-sitter-python: MIT.
Monaco Editor: MIT
(`studycode/ui/vendor/monaco/LICENSE`). IBM Plex: SIL Open Font License
(`studycode/ui/vendor/fonts/OFL-LICENSE`).
