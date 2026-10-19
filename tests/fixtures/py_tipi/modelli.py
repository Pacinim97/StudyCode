class Carrello:
    def __init__(self):
        self.righe = []

    def aggiungi(self, x):
        self.righe.append(x)
        return self

    def totale(self):
        return len(self.righe)

    @classmethod
    def vuoto(cls):
        return cls()


class Ordine:
    def __init__(self):
        self.carrello = Carrello()

    def conferma(self):
        return self.carrello.totale()


def crea_carrello() -> "Carrello":
    return costruisci()


def crea_senza_annotazione():
    c = Carrello()
    return c


def fabbrica():
    return crea_carrello()


def ordine_o_carrello(flag):
    if flag:
        return Ordine()
    return Carrello()


crea_lambda = lambda: Ordine()
