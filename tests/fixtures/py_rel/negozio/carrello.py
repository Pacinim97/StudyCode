from . import prodotti
from .prodotti import formatta as fmt


class Carrello:
    def __init__(self):
        self.righe = []

    def aggiungi(self, nome, prezzo):
        self.righe.append(prodotti.Prodotto(nome, prezzo))

    def totale(self):
        return fmt(sum(r.prezzo for r in self.righe))
