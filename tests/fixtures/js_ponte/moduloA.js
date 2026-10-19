// moduloA.js — factory
export function creaFormatter(prefisso) {
  return (dato) => `${prefisso}: ${dato}`;   // closure creata qui
}
