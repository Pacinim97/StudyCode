"""Esempio per la vista di flusso: i pacchetti sono divisi per tipo, il flusso li attraversa."""
from pkgA import porte, sistema
from pkgB import cve, db, punteggio
from pkgC import esegui


def main(host):
    sistema.verifica_os()
    base = db.carica()
    trovate = cve.cerca(base, host)
    voto = punteggio.calcola(trovate)
    esegui.scan(host)
    if voto > 5:
        porte.verifica(host)
    for c in trovate:
        punteggio.calcola([c])
    try:
        esegui.report(punteggio.calcola(trovate))
    except OSError:
        esegui.registra_errore()
    sistema.verifica_os()


if __name__ == "__main__":
    main("127.0.0.1")
