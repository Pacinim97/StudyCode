from formati import formatta, maiuscolo

AZIONI = {"cve": formatta, "upper": maiuscolo, "vuoto": lambda x: ""}


def esegui(tipo, dato):
    return AZIONI[tipo](dato)


def esegui_cve(dato):
    return AZIONI["cve"](dato)


def dinamico(obj, nome):
    return getattr(obj, nome)()
