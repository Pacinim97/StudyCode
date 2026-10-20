# StudyCode

Esploratore di codice locale per studiare un progetto: il codice al centro,
la struttura del progetto di lato e, sotto, le relazioni tra le funzioni anche
tra moduli diversi. Funziona offline, non usa la rete e non richiede privilegi
di amministratore.

Stato: **M3.3**. Grafo delle dipendenze per Python e JavaScript, con
**Prima → nodo → Dopo**: per ogni funzione, classe o costante si vede da cosa
dipende (chi la crea, cosa chiama, cosa usa) e chi la usa, in qualsiasi modulo.
Base: M1 (cartella, albero, codice, lettura/modifica) e M2 (indice dei simboli,
salto alla definizione).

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

## Cosa aggiunge la M3 (collegamenti tra moduli)

Il pannello **Collegamenti** mostra il nodo su cui ti trovi dentro il flusso del
repository, da sinistra a destra:

```
Prima · da cosa dipende   →   NODO   →   Dopo · chi lo usa
```

Esempio (il "nodo ponte"):

```js
// moduloA.js                          // moduloB.js
export function creaFormatter(p) {     import { creaFormatter } from './moduloA.js';
  return (d) => `${p}: ${d}`;          export const formattaCVE = creaFormatter('CVE');
}
// moduloC.js
import { formattaCVE } from './moduloB.js';
export const report = (lista) => lista.map(formattaCVE).join('\n');
```

Con il cursore su `formattaCVE` il pannello mostra:
**Prima** *creata da* `creaFormatter · moduloA.js` → **formattaCVE** →
**Dopo** *usata da* `report · moduloC.js`.

- **Nodi**: funzioni, metodi, classi e anche costanti/variabili di modulo
  (comprese quelle prodotte da una factory) e funzioni assegnate a un nome
  (`const report = (lista) => …`, `f = lambda x: …`).
- **Archi**, letti dal nodo al centro:
  - Prima: *creata da* (la factory che la produce), *estende*, *chiama*, *usa*;
  - Dopo: *crea*, *estesa da*, *chiamata da*, *usata da*, *importata da*.
  *Usa / usata da* sono gli usi per riferimento: una funzione passata come
  argomento (`lista.map(formattaCVE)`, `map(f, lista)`), restituita, assegnata,
  esportata. I nomi locali delle funzioni non creano collegamenti.
- **Quale nodo**: il nome sotto il cursore se è una definizione; la funzione o
  costante chiamata o usata se il cursore è su una chiamata o su un uso;
  altrimenti il nodo che contiene il cursore, o il modulo intero (allora Prima
  è ciò che usa il codice di primo livello, Dopo sono i file che lo importano).
- **Catena**: ▸ su una riga continua nella stessa direzione (a sinistra le
  dipendenze delle dipendenze, a destra chi usa chi lo usa): così si vede fin
  dove arriva l'effetto di una modifica. Le ricorsioni sono segnalate.
- **Clic** su una riga: a sinistra porta alla definizione, a destra al punto in
  cui il nodo viene usato. `Alt+←` torna indietro. **Blocca** tiene fermo il nodo.
- **Albero**: ◂ file e cartelle da cui il nodo dipende, ● il suo file, ▸ chi lo usa.
- **Affidabilità**: *certo* (lo dice il codice: import, alias, re-export,
  `self`/`this`, `super`, classi base, `modulo.f()`, `Classe.m()`, variabili di
  tipo noto come `c = Carrello()` / `new Carrello()` / `animale: Cane`),
  *probabile* (solo il nome coincide, con l'elenco dei candidati), *esterna*
  (Python, Node o librerie), *sconosciuta*.

### Funzioni dentro oggetti, chiamate dinamiche, decoratori

- **Oggetti e dizionari di modulo**: `const api = { formatta, log() {…} }` e
  `AZIONI = {"cve": formatta}`. `api.formatta()`, `api['log']()` e
  `AZIONI["cve"]()` sono collegati con certezza; `api[k]()` e `AZIONI[tipo]()`
  sono *probabili* con tutti i membri come candidati.
- **Chiamate dinamiche**: `getattr(obj, nome)()`, `obj[nome]()` su oggetti
  sconosciuti, `f()()` sono segnate *dinamica*: il destinatario si conosce solo
  quando il programma gira.
- **Decoratori** (Python): `@registra def speciale()` dà l'arco *decorata da*
  (Prima) e, dal lato del decoratore, *decora* (Dopo).

### Tipi dedotti dal codice (M3.3)

Per collegare `oggetto.metodo()` serve sapere di che classe è `oggetto`.
StudyCode lo ricava da quello che il codice dice, anche in catena:

- costruttori: `c = Carrello()`, `const c = new Carrello()`;
- annotazioni: `animale: Cane`, `def crea() -> Carrello`, JSDoc `@returns {Carrello}`;
- cosa restituiscono le funzioni: `return Carrello()`, `return new Carrello()`,
  `return crea()` (si segue la funzione chiamata), `return c` (con `c` di tipo
  noto), `return self` / `return this`, `return cls(...)` nei classmethod, il
  corpo di una arrow function o di una lambda (`() => new Ordine()`);
- attributi: `self.carrello = Carrello()` / `this.carrello = new Carrello()`, così
  `self.carrello.totale()` e `ordine.carrello.totale()` sono collegati;
- catene: `crea().aggiungi(2).totale()`, `Carrello().aggiungi(1)`.

Se una funzione può restituire classi diverse (`return Ordine()` in un ramo,
`return Carrello()` nell'altro) il collegamento è *probabile*. L'annotazione,
quando c'è, vale più del resto. Le funzioni che si richiamano a vicenda non
mandano in ciclo l'analisi.

### Annotazioni (modalità Modifica)

Quando l'analisi non può sapere dove porta una chiamata (*dinamica*,
*probabile*, *sconosciuta*), puoi indicarlo tu: in modalità **Modifica** clic su
✎ accanto alla chiamata (o su *Indica la destinazione* se il cursore è sulla
chiamata), cerca la funzione e salva. Il collegamento compare con l'etichetta
*indicato da te* in entrambe le colonne; ✕ lo rimuove.

Le annotazioni **non toccano il codice**: stanno in
`.studycode/annotazioni.json` nella cartella del progetto (si possono mettere in
git con il resto). Ogni annotazione ricorda file, funzione che contiene la
chiamata, testo e riga: se il codice si sposta vale la riga più vicina. Un file
di annotazioni rovinato viene ignorato, mai eseguito.

### Linguaggi

- **Python**: import assoluti, relativi, con alias, `import *`, re-export dai
  `__init__.py`; funziona anche se apri direttamente la cartella del pacchetto.
- **JavaScript** (`.js .mjs .cjs .jsx`): `import {a as b}`, `import x from`,
  `import * as ns`, `require()` anche destrutturato, `export default`,
  `export {a as b}`, `export … from`, `export *`, `module.exports`/`exports.x`;
  i percorsi relativi si risolvono con o senza estensione e con `index.js`.
- Bash, Rust e Java arrivano con la M4 (per ora solo evidenziazione).

Prestazioni misurate: libreria standard di Python (300.000 righe, 56.000
chiamate e 53.000 riferimenti) indicizzata in circa 6 secondi; codice di npm
(14.000 righe JS) in 0,3 secondi; ogni aggiornamento del pannello in pochi
millisecondi.

## Vista di flusso (M3.5)

Pulsante **Flusso** nella barra in alto, spento di default. L'albero delle
cartelle mostra come è *organizzato* il codice (pacchetti per tipo: check, CVE,
esecuzione…); il flusso mostra come *funziona*: i passi nell'ordine in cui il
programma li esegue, ognuno nella corsia del suo pacchetto o modulo.

- **Parti da**: StudyCode propone i punti di ingresso (funzioni `main`, codice
  eseguito all'avvio di un file, funzioni che nel progetto nessuno chiama, come
  i comandi richiamati dinamicamente). Con *Dalla funzione corrente* parti dalla
  funzione dove sta il cursore.
- **Pacchetti / Moduli**: le corsie sono le cartelle o i singoli file. In alto,
  i *passaggi* contano quante volte il flusso salta da una corsia all'altra.
- **Ordine**: si seguono le chiamate nell'ordine di esecuzione, con gli
  argomenti prima della chiamata che li usa (`decodifica(scarica(url))` →
  `scarica`, poi `decodifica`). Ogni funzione si espande la prima volta; dopo è
  segnata *già vista sopra*. *Profondità* limita quanto si scende.
- **Etichette**: *se*, *ciclo*, *try*, *se errore*, *richiamata dopo* (dentro una
  funzione anonima), *passata come valore*, *creata da* (nodo ponte),
  *ricorsione*, *continua* (c'è altro oltre la profondità scelta).
- Clic su un passo: i suoi collegamenti Prima/Dopo nel pannello sotto. Doppio
  clic (o Maiusc+Invio, o *Apri nel codice*): vai alla riga della chiamata.

È un ordine **statico**, letto dal codice: quale ramo di un `if` venga preso, e
quante volte giri un ciclo, si saprà solo con l'analisi a runtime (V2). Le
chiamate incerte sono nascoste; *anche i collegamenti probabili* le mostra, senza
scendere al loro interno.

## Modalità analisi (M3.4)

Pulsante **Analisi** nella barra in alto. Serve per studiare codice di cui non
ti fidi (per esempio un campione sospetto dentro una macchina virtuale).

- **Sola lettura bloccata**: Modifica è disattivata e il backend Python rifiuta
  salvataggi e annotazioni; nella cartella del progetto non viene scritto nulla,
  nemmeno `.studycode/`. Resta attiva anche alla riapertura dell'app, finché non
  la spegni dallo stesso pulsante.
- **Scheda Punti sensibili** nel pannello Relazioni (disponibile anche fuori
  dalla modalità analisi): chiamate a funzioni potenzialmente pericolose, divise
  in *esecuzione* (subprocess, os.system, eval/exec, child_process), *dinamica*
  (getattr, `obj[nome]()`), *offuscamento* (base64, atob, marshal, zlib), *rete*
  (socket, urllib, requests, fetch), *file* (apertura, scrittura, cancellazione)
  e *crittografia*. I nomi vengono riconosciuti dopo aver seguito import e alias
  (`from subprocess import run as r` → `subprocess.run`).
- Clic su una riga: salta al punto, blocca il pannello sulla funzione che lo
  contiene e mostra la catena **Prima → funzione → Dopo**, cioè da dove arrivano
  i dati e dove va il risultato. Con ▸ la catena si segue nei moduli.

Limiti: è un'analisi statica per nomi, **non un antivirus**. Un elenco vuoto
non vuol dire codice sicuro: codice offuscato bene, stringhe costruite a pezzi o
binari sfuggono. StudyCode legge il codice e non lo esegue mai, ma il malware può
colpire chi lo apre con altri programmi: lavora comunque in una VM isolata, senza
rete e senza cartelle condivise. I file minimizzati (`.min.js`, bundle, righe
oltre 3000 caratteri) vengono saltati dall'indice.

## Sicurezza

- L'app legge solo dentro la cartella scelta: percorsi con `..`, percorsi
  assoluti e collegamenti simbolici che puntano fuori vengono rifiutati.
- La sola lettura è applicata anche nel backend Python, non solo
  nell'interfaccia.
- Le scritture sono atomiche (file temporaneo e poi sostituzione) e non
  possono creare file nuovi. L'unica eccezione è `.studycode/annotazioni.json`,
  che StudyCode crea solo in modalità Modifica quando salvi un'annotazione: nome
  fisso, dentro la cartella del progetto, niente collegamenti simbolici.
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
│  ├─ sensitive.py   punti sensibili (esecuzione, rete, offuscamento…)
│  ├─ flow.py        vista di flusso: punti di ingresso, passi in ordine, corsie
│  ├─ annotations.py annotazioni in .studycode/annotazioni.json
│  └─ parsers/       un parser per linguaggio (python.py, javascript.py)
└─ ui/               index.html, app.css, app.js, i18n.js, vendor/
tests/               pytest + controllo interfaccia + fixtures/ (py_*, js_*, miopacchetto)
```

## Piano

| Milestone | Contenuto |
|---|---|
| M1 ✓ | cartella, albero, codice, lettura/modifica, temi, IT/EN |
| M2 ✓ | parser e indice dei simboli per Python (tree-sitter), salto alla definizione |
| M3 ✓ | grafo Prima → nodo → Dopo per Python e JavaScript, nodi ponte, catene |
| V1.1 | funzioni e classi dentro l'albero |
| M3.2 ✓ | funzioni dentro oggetti, chiamate dinamiche, decoratori, annotazioni |
| M3.3 ✓ | tipi dedotti da return, annotazioni, attributi e catene di chiamate |
| M3.4 ✓ | modalità analisi (sola lettura bloccata) e punti sensibili con catena Prima/Dopo |
| M3.5 ✓ | vista di flusso, spenta di default (pulsante in alto): da un punto di ingresso, la sequenza ordinata dei passi disegnata su corsie, una per pacchetto/modulo, più il riepilogo pacchetto → pacchetto con il numero di passaggi. Ordine statico: rami (if, cicli) e chiamate dinamiche segnati come tali |
| M4 | relazioni per Bash, Rust, Java, TypeScript (JavaScript anticipato in M3) |
| M5 | stampa ed export PDF, `.exe` e installer |
| V2 | analisi a runtime **facoltativa, spenta di default**: si attiva solo per scelta dell'utente, a progetto già caricato, e registra le chiamate reali eseguendo programma o test (archi *osservati*). Mai disponibile in modalità analisi senza conferma esplicita |
| V2 | pannello librerie, spento di default e riducibile: per ogni libreria importata mostra le funzioni *usate qui* (offline) e quelle *disponibili*, con le categorie sensibili evidenziate. Prima legge la libreria installata nel progetto senza eseguirla; la rete serve solo per ciò che manca e solo a questo modulo: JSON da un elenco fisso di fonti ufficiali (PyPI, npm, crates.io/docs.rs, Maven Central, docs.python.org), HTTPS, niente cookie né redirect esterni, nessuna pagina web caricata nell'app, escono solo nome e versione della libreria, risultati in cache. In modalità analisi resta bloccato finché non lo confermi esplicitamente |
| V2 | vista di flusso con l'ordine *osservato* durante l'analisi a runtime, sovrapposto a quello statico |
| V3 | altre integrazioni esterne; terminale integrato (xterm.js + pywinpty), pannello facoltativo spento di default |

## Licenze

StudyCode: MIT (vedi `LICENSE`). tree-sitter, tree-sitter-python e
tree-sitter-javascript: MIT.
Monaco Editor: MIT
(`studycode/ui/vendor/monaco/LICENSE`). IBM Plex: SIL Open Font License
(`studycode/ui/vendor/fonts/OFL-LICENSE`).
