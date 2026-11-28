#!/usr/bin/env bash
# Tacita unter Linux installieren: ./install-linux.sh [Quelle] [Arbeitsordner]
# Tesseract mit Deutsch vorher über die Paketverwaltung installieren (z. B. tesseract + tesseract-data-deu).
set -euo pipefail
src="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
ws="${2:-$HOME/Dokumente/Tacita}"
command -v tesseract >/dev/null || { echo "Tesseract fehlt"; exit 1; }
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
# CPU-Variante von PyTorch, die CUDA-Variante wäre mehrere GB groß
uv tool install --force --python 3.12 "tacita[ner] @ $src" \
  --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match
tacita modell-laden
tacita einrichten "$ws"
tacita check "$ws"
