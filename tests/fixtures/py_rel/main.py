from negozio import Prodotto
from negozio.carrello import Carrello


def avvia():
    c = Carrello()
    c.aggiungi("pane", 1.5)
    p = Prodotto.gratis("acqua")
    print(p.descrivi(), c.totale())


avvia()
