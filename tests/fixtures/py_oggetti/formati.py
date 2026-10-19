def formatta(x):
    return f"[{x}]"


def maiuscolo(x):
    return x.upper()


def registra(funzione):
    """Decoratore che registra una funzione."""
    return funzione


@registra
def speciale():
    return formatta("speciale")
