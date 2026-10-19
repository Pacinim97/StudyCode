export class Base {
  saluta() { return this.nome(); }
  nome() { return 'base'; }
}

export class Carrello extends Base {
  constructor() { super(); this.righe = []; }
  aggiungi(riga) { this.righe.push(riga); return this.saluta(); }
}
