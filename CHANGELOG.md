# Modifiche

## 1.0.0 — V1 (20/10/2026)

Prima versione completa. La M4 (Bash, Rust, Java, TypeScript) passa alla V2.

- **M5** Stampa ed export PDF del codice (colorato, con i numeri di riga), dei
  collegamenti Prima/Dopo e della vista di flusso (pulsante *Stampa*, Ctrl+P).
- **M5** `StudyCode.exe` con PyInstaller (`build_exe.bat`), zip portabile e
  installer Inno Setup per l'utente corrente, senza diritti di amministratore.
- `StudyCode.exe --check` e `--version`; versione nel titolo della finestra.

## 0.8.0 — M3.5

- Vista di flusso: da un punto di ingresso, i passi in ordine di esecuzione su
  corsie per pacchetto o modulo; passaggi tra corsie; rami, cicli, try/except,
  callback, ricorsione e nodi ponte segnati; profondità regolabile.

## 0.7.0 — M3.4

- Modalità analisi: sola lettura imposta anche dal backend, resta attiva al riavvio.
- Scheda *Punti sensibili* (esecuzione, dinamica, offuscamento, rete, file,
  crittografia) con salto alla catena Prima/Dopo.
- I file minimizzati non vengono più indicizzati.

## 0.6.0 — M3.3

- Tipi dedotti da return, annotazioni, attributi e catene di chiamate.

## M3.2

- Funzioni dentro oggetti e dizionari, chiamate dinamiche, decoratori,
  annotazioni dell'utente in `.studycode/annotazioni.json`.

## M3

- Grafo Prima → nodo → Dopo tra moduli per Python e JavaScript, nodi ponte.

## M2

- Indice dei simboli con tree-sitter, definizioni, salto e ritorno (F12, Alt+←).

## M1

- Cartella, albero, codice in Monaco, lettura/modifica, temi, italiano/inglese.
