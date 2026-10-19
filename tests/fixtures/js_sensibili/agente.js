// Campione di prova per la modalità analisi: NON è malware, non viene mai eseguito.
const cp = require('child_process');
const fs = require('fs');

export function avvia(cmd) {
  cp.exec(cmd);
  fs.writeFileSync('x.txt', atob('aGk='));
  eval('1 + 1');
  return fetch('http://esempio.invalid/x');
}

export function innocua(a, b) { return a + b; }
