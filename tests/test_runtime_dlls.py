"""Prüfung der Windows-Laufzeit-DLLs im Programmordner (scripts/check_runtime_dlls.py).

Auf frischen Rechnern fehlt die Visual-C++-Laufzeit. Der CI-Runner hat sie immer, deshalb muss die
Prüfung statisch an den Importtabellen ansetzen statt am Starten.
"""
import importlib.util
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_runtime_dlls", ROOT / "scripts" / "check_runtime_dlls.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


def _pe(imports: list[str], delay: list[str] = ()) -> bytes:
    """Minimale PE32+-Datei mit einer Sektion, die Import- und Delay-Import-Tabelle enthält."""
    sect_rva, sect_raw = 0x1000, 0x200
    body = bytearray()
    names = {}
    for n in [*imports, *delay]:
        names[n] = sect_rva + len(body)
        body += n.encode() + b"\0"
    while len(body) % 4:
        body += b"\0"
    imp_rva = sect_rva + len(body)
    for n in imports:
        body += struct.pack("<IIIII", 0, 0, 0, names[n], 0)
    body += b"\0" * 20
    delay_rva = sect_rva + len(body)
    for n in delay:
        body += struct.pack("<IIIIIIII", 1, names[n], 0, 0, 0, 0, 0, 0)
    body += b"\0" * 32

    opt = bytearray(240)
    struct.pack_into("<H", opt, 0, 0x20B)
    struct.pack_into("<I", opt, 108, 16)  # NumberOfRvaAndSizes
    struct.pack_into("<II", opt, 112 + 8 * 1, imp_rva, 20 * (len(imports) + 1))
    if delay:
        struct.pack_into("<II", opt, 112 + 8 * 13, delay_rva, 32 * (len(delay) + 1))
    coff = struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, len(opt), 0x2022)
    section = struct.pack("<8sIIIIIIHHI", b".rdata", len(body), sect_rva, len(body), sect_raw, 0, 0, 0, 0, 0x40000040)
    dos = bytearray(0x40)
    dos[:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)
    head = bytes(dos) + b"PE\0\0" + coff + bytes(opt) + section
    return head.ljust(sect_raw, b"\0") + bytes(body)


def test_reads_imports_and_delay_imports(tmp_path):
    f = tmp_path / "x.pyd"
    f.write_bytes(_pe(["KERNEL32.dll", "MSVCP140.dll"], delay=["VCOMP140.DLL"]))
    assert check.imported_dlls(f) == ["kernel32.dll", "msvcp140.dll", "vcomp140.dll"]


def test_missing_msvcp140_is_reported(tmp_path):
    # Genau der Fall aus der Win11-VM: pymupdf/_extra.pyd braucht MSVCP140.dll, die Engine hat nur vcruntime
    eng = tmp_path / "engine"
    (eng / "Lib" / "site-packages" / "pymupdf").mkdir(parents=True)
    (eng / "vcruntime140.dll").write_bytes(_pe(["KERNEL32.dll"]))
    (eng / "Lib" / "site-packages" / "pymupdf" / "_extra.pyd").write_bytes(
        _pe(["MSVCP140.dll", "VCRUNTIME140.dll", "python312.dll"]))
    missing = check.missing_runtime_dlls(eng)
    assert [(p.name, dll) for p, dll in missing] == [("_extra.pyd", "msvcp140.dll")]


def test_runtime_next_to_python_or_importer_is_fine(tmp_path):
    eng = tmp_path / "engine"
    sub = eng / "Lib" / "site-packages" / "torch" / "lib"
    sub.mkdir(parents=True)
    (eng / "msvcp140.dll").write_bytes(_pe(["VCRUNTIME140.dll"]))
    (eng / "vcruntime140.dll").write_bytes(_pe([]))
    (sub / "vcomp140.dll").write_bytes(_pe([]))
    (sub / "torch_cpu.dll").write_bytes(_pe(["MSVCP140.dll", "VCOMP140.DLL"]))
    assert check.missing_runtime_dlls(eng) == []


def test_os_and_mangled_names_are_ignored(tmp_path):
    # api-ms-win-*/ucrtbase liefert Windows selbst, delvewheel-Kopien (msvcp140-<hash>.dll) liegen in *.libs
    eng = tmp_path / "engine"
    eng.mkdir()
    (eng / "a.pyd").write_bytes(_pe(["api-ms-win-crt-runtime-l1-1-0.dll", "ucrtbase.dll",
                                     "msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll"]))
    assert check.missing_runtime_dlls(eng) == []
