"""Factory: crea funzioni di formattazione."""


def crea_formatter(prefisso):
    return lambda dato: f"{prefisso}: {dato}"  # closure creata qui
