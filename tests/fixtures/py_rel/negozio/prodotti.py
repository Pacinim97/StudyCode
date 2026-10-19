import json


class Base:
    def descrivi(self):
        return self.nome_completo()

    def nome_completo(self):
        return "base"


class Prodotto(Base):
    def __init__(self, nome, prezzo):
        self.nome = nome
        self.prezzo = prezzo

    def nome_completo(self):
        return self.nome.upper()

    def descrivi(self):
        testo = super().descrivi()
        return json.dumps({"testo": testo, "prezzo": formatta(self.prezzo)})

    @classmethod
    def gratis(cls, nome):
        return cls(nome, 0)


def formatta(valore):
    def arrotonda(x):
        return round(x, 2)
    return f"{arrotonda(valore)} €"
