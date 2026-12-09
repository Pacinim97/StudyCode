#!/usr/bin/env bash
set -euo pipefail
D="${XDG_DATA_HOME:-$HOME/.local/share}"
rm -rf "$D/studycode" "$HOME/.local/bin/studycode" "$D/applications/studycode.desktop" "$D/icons/hicolor/256x256/apps/studycode.png"
update-desktop-database "$D/applications" 2>/dev/null || true
echo "StudyCode rimosso. Le impostazioni restano in ~/.config/studycode (cancellale a mano se vuoi)."
