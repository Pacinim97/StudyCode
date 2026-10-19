class Saluto:
    """Un saluto da stampare."""

    def __init__(self, nome):
        self.nome = nome

    def testo(self):
        return f"Ciao {self.nome}"

    def stampa(self):
        print(self.testo())


def saluta(nome):
    """Stampa un saluto."""
    Saluto(nome).stampa()
