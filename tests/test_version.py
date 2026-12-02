"""Die Version steht an drei Stellen, alle müssen beim Hochzählen mitgehen."""
import re
import tomllib
from pathlib import Path

from tacita import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_versions_agree():
    py = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    app = re.search(r'^version = "([^"]+)"', (ROOT / "app" / "Cargo.toml").read_text(), re.M).group(1)
    assert __version__ == py == app
