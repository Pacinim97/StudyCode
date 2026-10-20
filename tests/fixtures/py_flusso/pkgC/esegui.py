class Esecutore:
    def __init__(self):
        self.log = []

    def run(self, host):
        return self.run(host[1:]) if host else host


def scan(host):
    e = Esecutore()
    return e.run(host)


def report(testo):
    return str(testo)


def registra_errore():
    return None
