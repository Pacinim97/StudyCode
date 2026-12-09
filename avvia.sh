#!/usr/bin/env bash
# Avvia StudyCode su Linux (Fedora). La prima volta crea .venv e installa le dipendenze Python.
# Servono i pacchetti di sistema per la finestra (vedi README, sezione Linux).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

if [ ! -f studycode/__main__.py ]; then
    echo "Struttura non valida: manca la cartella studycode accanto a questo file." >&2
    exit 1
fi

if [ ! -x .venv/bin/python ]; then
    echo "Prima installazione: creo l'ambiente .venv ..."
    # --system-site-packages: PyGObject (gi) arriva da dnf, non da pip
    python3 -m venv --system-site-packages .venv
    .venv/bin/python -m pip install --upgrade pip
fi

if ! cmp -s requirements.txt .venv/requirements.installed 2>/dev/null; then
    echo "Installo o aggiorno le dipendenze ..."
    .venv/bin/python -m pip install -r requirements.txt
    cp requirements.txt .venv/requirements.installed
fi

if ! .venv/bin/python -c "import gi; gi.require_version('Gtk','3.0'); gi.require_version('WebKit2','4.1')" 2>/dev/null; then
    echo "Mancano i componenti grafici. Installa con:" >&2
    echo "  sudo dnf install python3-gobject gtk3 webkit2gtk4.1" >&2
    exit 1
fi

exec .venv/bin/python -m studycode "$@"
