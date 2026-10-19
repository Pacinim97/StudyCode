"""Higher-order che produce l'output."""
from modulo_b import formatta_cve


def report(lista):
    return "\n".join(map(formatta_cve, lista))


riassunto = lambda lista: report(lista[:3])
