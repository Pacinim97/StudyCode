from modelli import Carrello, crea_carrello, crea_lambda, crea_senza_annotazione, fabbrica, ordine_o_carrello


def usa():
    a = crea_carrello()
    a.totale()
    b = crea_senza_annotazione()
    b.totale()
    c = fabbrica()
    c.totale()
    d = Carrello.vuoto()
    d.totale()
    e = Carrello().aggiungi(1)
    e.totale()
    crea_carrello().aggiungi(2).totale()
    f = ordine_o_carrello(True)
    f.totale()
    g = crea_lambda()
    g.conferma()
    g.carrello.totale()
