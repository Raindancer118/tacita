#!/usr/bin/env bash
# Tarnkappe unter Linux installieren: ./install-linux.sh [Quelle] [Arbeitsordner]
# Tesseract mit Deutsch vorher über die Paketverwaltung installieren (z. B. tesseract + tesseract-data-deu).
set -euo pipefail
src="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
ws="${2:-$HOME/Dokumente/Tarnkappe}"
command -v tesseract >/dev/null || { echo "Tesseract fehlt"; exit 1; }
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
# CPU-Variante von PyTorch, die CUDA-Variante wäre mehrere GB groß
uv tool install --force --python 3.12 "tarnkappe[ner] @ $src" \
  --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match
tarnkappe modell-laden
tarnkappe einrichten "$ws"
tarnkappe check "$ws"
