export class Carrello {
  constructor() { this.righe = []; }
  aggiungi(x) { this.righe.push(x); return this; }
  totale() { return this.righe.length; }
  static vuoto() { return new Carrello(); }
}

export class Ordine {
  constructor() { this.carrello = new Carrello(); }
  conferma() { return this.carrello.totale(); }
}

/** Crea un carrello da una configurazione.
 * @returns {Carrello} */
export function daJsdoc(conf) { return build(conf); }

export function crea() { return new Carrello(); }

export const creaArrow = () => new Ordine();
