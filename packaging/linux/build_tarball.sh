#!/usr/bin/env bash
# Crea dist/StudyCode-<versione>-linux.tar.gz da distribuire (senza .venv, .git, test pesanti).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/../.."
VER=$(python3 -c "import re;print(re.search(r'__version__ = \"([^\"]+)\"',open('studycode/__init__.py').read()).group(1))")
mkdir -p dist
tar --exclude='.git' --exclude='.venv*' --exclude='dist' --exclude='build' --exclude='__pycache__' \
    --transform "s|^\.|StudyCode-$VER|" -czf "dist/StudyCode-$VER-linux.tar.gz" .
echo "Creato dist/StudyCode-$VER-linux.tar.gz"
