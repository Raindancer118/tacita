"""Prüft, ob die Engine alle Visual-C++-Laufzeit-DLLs mitbringt, die ihre .pyd/.dll importieren.

Frische Windows-Rechner haben die VC++-Laufzeit nicht, der CI-Runner schon. Deshalb wird statisch an den
PE-Importtabellen geprüft. Nur Standardbibliothek, läuft mit der mitgelieferten python.exe -I.

    python check_runtime_dlls.py <engine-ordner>
"""
import re
import struct
import sys
from pathlib import Path

# DLLs aus dem VC++-Redistributable. ucrtbase und api-ms-win-* gehören zu Windows selbst.
RUNTIME = re.compile(r"^(msvcp140(_\w+)?|vcruntime140(_\w+)?|concrt140|vcomp140|vccorlib140|mfc140\w*)\.dll$")


def _rva_to_offset(rva: int, sections: list[tuple[int, int, int]]) -> int | None:
    for va, size, raw in sections:
        if va <= rva < va + size:
            return raw + rva - va
    return None


def _cstr(data: bytes, off: int) -> str:
    end = data.index(b"\0", off)
    return data[off:end].decode("ascii", "replace")


def imported_dlls(path: Path) -> list[str]:
    """Kleingeschriebene Namen aller importierten DLLs (normal und verzögert), in Tabellenreihenfolge."""
    data = path.read_bytes()
    if data[:2] != b"MZ":
        return []
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        return []
    n_sections, opt_size = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    dirs = opt + (112 if struct.unpack_from("<H", data, opt)[0] == 0x20B else 96)
    sec = opt + opt_size
    sections = []
    for i in range(n_sections):
        vsize, va, rawsize, raw = struct.unpack_from("<IIII", data, sec + 40 * i + 8)
        sections.append((va, max(vsize, rawsize), raw))

    names = []
    imp_rva = struct.unpack_from("<I", data, dirs + 8 * 1)[0]
    off = _rva_to_offset(imp_rva, sections) if imp_rva else None
    while off is not None:
        name_rva = struct.unpack_from("<I", data, off + 12)[0]
        if not name_rva:
            break
        names.append(_cstr(data, _rva_to_offset(name_rva, sections)))
        off += 20
    delay_rva = struct.unpack_from("<I", data, dirs + 8 * 13)[0]
    off = _rva_to_offset(delay_rva, sections) if delay_rva else None
    while off is not None:
        name_rva = struct.unpack_from("<I", data, off + 4)[0]
        if not name_rva:
            break
        names.append(_cstr(data, _rva_to_offset(name_rva, sections)))
        off += 32
    return [n.lower() for n in names]


def missing_runtime_dlls(engine: Path) -> list[tuple[Path, str]]:
    """(Datei, DLL) für jede VC++-Laufzeit-DLL, die weder neben python.exe noch neben der Datei liegt."""
    root = {p.name.lower() for p in engine.iterdir() if p.is_file()}
    missing = []
    for f in sorted(engine.rglob("*")):
        if f.suffix.lower() not in (".pyd", ".dll") or not f.is_file():
            continue
        here = {p.name.lower() for p in f.parent.iterdir()}
        for dll in imported_dlls(f):
            if RUNTIME.match(dll) and dll not in root and dll not in here:
                missing.append((f, dll))
    return missing


def main(argv: list[str]) -> int:
    engine = Path(argv[1])
    missing = missing_runtime_dlls(engine)
    for f, dll in missing:
        print(f"FEHLT {dll} für {f.relative_to(engine)}")
    print(f"{len(missing)} fehlende Laufzeit-DLLs" if missing else "Alle Laufzeit-DLLs vorhanden")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
