"""Regression gegen MultiGraSCCo. Läuft nur, wenn TACITA_GRASCCO auf MultiGraSCCo_annotations.zip zeigt."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ZIP = os.environ.get("TACITA_GRASCCO")
MINDEST = {"German": 0.92, "English": 0.89}


@pytest.mark.skipif(not ZIP, reason="TACITA_GRASCCO nicht gesetzt")
@pytest.mark.parametrize("sprache", ["German", "English"])
def test_grascco_recall(sprache):
    script = Path(__file__).parents[1] / "benchmarks" / "messen.py"
    out = subprocess.run([sys.executable, str(script), "grascco", ZIP, "--sprache", sprache, "--ki"], capture_output=True,
                         text=True, timeout=1800).stdout
    gesamt = next(line for line in out.splitlines() if line.startswith("GESAMT"))
    quote = float(gesamt.split()[-1].rstrip("%")) / 100
    erhalten = float(next(line for line in out.splitlines() if line.startswith("Normale")).split()[3].rstrip("%")) / 100
    assert quote >= MINDEST[sprache], out
    assert erhalten >= 0.95, out
