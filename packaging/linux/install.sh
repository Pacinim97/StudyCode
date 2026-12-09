#!/usr/bin/env bash
# Installa StudyCode per l'utente corrente (nessun diritto di root):
#   ~/.local/share/studycode  (programma + .venv)
#   ~/.local/bin/studycode    (comando)
#   ~/.local/share/applications/studycode.desktop (voce nel menu)
set -euo pipefail
SRC="$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/studycode"
BIN="$HOME/.local/bin"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"

if ! python3 -c "import gi; gi.require_version('Gtk','3.0'); gi.require_version('WebKit2','4.1')" 2>/dev/null; then
    echo "Mancano i componenti grafici. Esegui prima:" >&2
    echo "  sudo dnf install python3-gobject gtk3 webkit2gtk4.1" >&2
    exit 1
fi

mkdir -p "$DEST" "$BIN" "$APPS" "$ICONS"
rm -rf "$DEST/studycode"
cp -r "$SRC/studycode" "$DEST/studycode"
cp "$SRC/requirements.txt" "$SRC/avvia.sh" "$SRC/LICENSE" "$DEST/"
chmod +x "$DEST/avvia.sh"
cp "$SRC/packaging/studycode.png" "$ICONS/studycode.png"

ln -sf "$DEST/avvia.sh" "$BIN/studycode"
sed "s|@EXEC@|$DEST/avvia.sh|" "$SRC/packaging/linux/studycode.desktop" > "$APPS/studycode.desktop"
update-desktop-database "$APPS" 2>/dev/null || true

# prepara subito l'ambiente (serve internet solo qui)
"$DEST/avvia.sh" --version
echo "Fatto. Cerca \"StudyCode\" nel menu delle applicazioni, oppure lancia: studycode"
echo "(assicurati che ~/.local/bin sia nel PATH)"
