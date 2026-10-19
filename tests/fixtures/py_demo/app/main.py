"""Punto di ingresso del programma di prova."""
import os

from . import config
from .servizi.saluti import Saluto as S
from .servizi.saluti import saluta


def main():
    nome = os.environ.get("NOME", config.NOME_PREDEFINITO)
    saluta(nome)
    S(nome).stampa()


if __name__ == "__main__":
    main()
