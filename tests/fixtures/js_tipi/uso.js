import { Carrello, crea, creaArrow, daJsdoc } from './modelli.js';

export function usa() {
  const a = crea();
  a.totale();
  const b = creaArrow();
  b.conferma();
  const c = daJsdoc({});
  c.totale();
  const d = Carrello.vuoto();
  d.totale();
  const e = new Carrello().aggiungi(1);
  e.totale();
  crea().aggiungi(2).totale();
  b.carrello.totale();
}
