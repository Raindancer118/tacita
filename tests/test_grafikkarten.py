"""Welches Sprachmodell passt auf welche Grafikkarte? Speicher bestimmt, was hineinpasst, die Speicherbandbreite, wie
schnell es rechnet, EuroEval Deutsch, wie gut es ist. Für jede Kartenklasse gibt es eine klare Empfehlung."""
import pytest

from tacita import llm_runtime as rt
from tacita.grafikkarten import bandbreite
from tacita.hardware import Hardware


def hw(name=None, vram=0.0, ram=64.0):
    gpus = [{"name": name, "vram_gb": vram}] if name else []
    return Hardware(cpu_name="x", cores_logical=16, cores_physical=8, ram_gb=ram, gpus=gpus, battery=False,
                    on_battery=False, ollama=False, ollama_models=[])


@pytest.mark.parametrize("name,gbs", [
    ("NVIDIA GeForce RTX 5090", 1792), ("NVIDIA GeForce RTX 5080", 960), ("NVIDIA GeForce RTX 5070 Ti", 896),
    ("NVIDIA GeForce RTX 5070", 672), ("NVIDIA GeForce RTX 5060 Ti", 448), ("NVIDIA GeForce RTX 5060", 448),
    ("NVIDIA GeForce RTX 4090", 1008), ("NVIDIA GeForce RTX 4070 Ti SUPER", 672), ("NVIDIA GeForce RTX 4070 Ti", 504),
    ("NVIDIA GeForce RTX 4060 Ti", 288), ("NVIDIA GeForce RTX 3090", 936), ("NVIDIA GeForce RTX 3060", 360),
    ("AMD Radeon RX 9070 XT", 640), ("AMD Radeon RX 7900 XTX", 960), ("AMD Radeon RX 7900 XT", 800),
    ("Intel(R) Arc(TM) B580 Graphics", 456), ("NVIDIA RTX PRO 6000 Blackwell Workstation Edition", 1792),
    ("Quadro T1000", 160),
])
def test_known_cards_have_their_bandwidth(name, gbs):
    assert bandbreite(name, 0) == gbs


def test_unknown_cards_get_a_cautious_guess():
    assert 200 <= bandbreite("Unbekannte Karte 3000", 16.0) <= 500
    assert bandbreite("Unbekannte Karte 3000", 8.0) < bandbreite("Unbekannte Karte 3000", 24.0)


@pytest.mark.parametrize("name,vram,best", [
    ("NVIDIA GeForce RTX 5060", 8.0, "qwen3.5-9b"),
    ("NVIDIA GeForce RTX 4060", 8.0, "qwen3.5-9b"),
    ("NVIDIA GeForce RTX 2060", 6.0, "qwen3-4b"),
    ("NVIDIA GeForce RTX 3080", 10.0, "gemma4-12b"),
    ("NVIDIA GeForce RTX 3060", 12.0, "gemma4-12b"),
    ("NVIDIA GeForce RTX 5070", 12.0, "gemma4-12b"),
    ("NVIDIA GeForce RTX 5060 Ti", 16.0, "mistral-small-3.2"),
    ("NVIDIA GeForce RTX 5080", 16.0, "mistral-small-3.2"),
    ("NVIDIA GeForce RTX 4060 Ti", 16.0, "gemma4-12b"),  # 288 GB/s: das 24B-Modell wäre zu langsam
    ("AMD Radeon RX 7900 XT", 20.0, "gemma4-31b"),
    ("NVIDIA GeForce RTX 4090", 24.0, "qwen3.8-27b"),
    ("AMD Radeon RX 7900 XTX", 24.0, "qwen3.8-27b"),
    ("NVIDIA GeForce RTX 5090", 32.0, "qwen3.8-27b-q8"),
    ("NVIDIA RTX PRO 6000 Blackwell Workstation Edition", 96.0, "qwen3.8-27b-q8"),
    ("Tesla P40", 24.0, "qwen3.5-35b-a3b"),  # viel, aber langsamer Speicher: das MoE-Modell
])
def test_every_card_class_gets_its_best_model(name, vram, best):
    assert rt.empfehlung(hw(name, vram)) == best


def test_without_a_fitting_card_there_is_no_recommendation():
    assert rt.empfehlung(hw("Quadro T1000", 4.0, ram=31.0)) is None
    assert rt.empfehlung(hw(ram=16.0)) is None


def test_each_step_says_how_long_a_page_takes():
    steps = {s["id"]: s for s in rt.stufen(hw("NVIDIA GeForce RTX 4090", 24.0))}
    fast, slow = steps["qwen3-4b"]["sekunden_pro_seite"], steps["qwen3.8-27b"]["sekunden_pro_seite"]
    assert 0 < fast < slow < 20
    assert steps["qwen3.8-27b"]["tempo"] == "schnell"
    assert steps["qwen3.8-27b-q8"]["tempo"] in ("langsam", "sehr langsam"), "passt nicht ganz auf die Karte"
    cpu = {s["id"]: s for s in rt.stufen(hw(ram=32.0))}
    assert cpu["qwen3-4b"]["sekunden_pro_seite"] > 20
    assert all(s["euroeval"] is None or 1.0 < s["euroeval"] < 3.0 for s in steps.values())


def test_with_offloading_a_small_card_gets_a_much_better_moe_model():
    """Eingeschaltet legt llama.cpp die Experten großer MoE-Modelle in den Arbeitsspeicher. Auf einer Karte mit 8 GB
    läuft dann Qwen3.5 35B statt Qwen3.5 9B: im Deutschen deutlich besser, langsamer, aber noch brauchbar."""
    karte = hw("NVIDIA GeForce RTX 3060 Ti", 8.0, ram=32.0)
    assert rt.empfehlung(karte) == "qwen3.5-9b", "ohne Schalter bleibt alles wie bisher"
    assert rt.empfehlung(karte, auslagern=True) == "qwen3.5-35b-a3b"
    steps = {s["id"]: s for s in rt.stufen(karte, auslagern=True)}
    big = steps["qwen3.5-35b-a3b"]
    assert big["ausgelagert"] and big["tempo"] in ("schnell", "langsam") and 10 < big["sekunden_pro_seite"] <= 30
    assert not steps["qwen3.8-27b"]["ausgelagert"], "dichte Modelle lassen sich so nicht teilen"
    assert not steps["qwen3.5-9b"]["ausgelagert"], "passt ohnehin auf die Karte"


def test_offloading_needs_enough_ram():
    karte = hw("NVIDIA GeForce RTX 3060 Ti", 8.0, ram=16.0)
    assert rt.empfehlung(karte, auslagern=True) == "qwen3.5-9b", "35B-Experten passen nicht in 16 GB"


def test_offloading_changes_nothing_when_the_best_model_fits_anyway():
    assert rt.empfehlung(hw("NVIDIA GeForce RTX 4090", 24.0), auslagern=True) == "qwen3.8-27b"


def test_server_keeps_experts_in_ram_only_when_asked():
    from pathlib import Path
    args = " ".join(rt.server_args(Path("m.gguf"), 1, None, experten_ram=True))
    assert "--cpu-moe" in args and "-ngl 99" in args
    assert "--cpu-moe" not in " ".join(rt.server_args(Path("m.gguf"), 1, None))


def _gguf(path, arch="qwen35moe", blocks=40):
    """Kleinster GGUF-Kopf: Version 3, keine Tensoren, Architektur und Schichtzahl."""
    import struct

    def s(x):
        b = x.encode()
        return struct.pack("<Q", len(b)) + b
    kv = s("general.architecture") + struct.pack("<I", 8) + s(arch)
    kv += s("general.tags") + struct.pack("<IIQ", 9, 8, 2) + s("a") + s("bc")  # Liste überspringen können
    kv += s(f"{arch}.block_count") + struct.pack("<II", 4, blocks)
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, 3) + kv)
    return path


def test_the_layer_count_is_read_from_the_model_file(tmp_path):
    assert rt.gguf_bloecke(_gguf(tmp_path / "m.gguf", blocks=48)) == 48
    (tmp_path / "kaputt.gguf").write_bytes(b"nicht gguf")
    assert rt.gguf_bloecke(tmp_path / "kaputt.gguf") is None


def test_fine_offloading_keeps_as_many_experts_on_the_card_as_fit():
    m = next(x for x in rt.MODELLE if x["id"] == "qwen3.5-35b-a3b")
    on_12 = rt.n_cpu_moe(m, 12.0, 40)
    on_8 = rt.n_cpu_moe(m, 8.0, 40)
    assert 10 < on_12 < on_8 <= 40, (on_12, on_8)
    assert rt.n_cpu_moe(m, 48.0, 40) == 0


def test_fine_offloading_is_faster_on_a_12_gb_card():
    karte = hw("NVIDIA GeForce RTX 3060", 12.0, ram=32.0)
    grob = {s["id"]: s for s in rt.stufen(karte, auslagern=True)}["qwen3.5-35b-a3b"]["sekunden_pro_seite"]
    fein = {s["id"]: s for s in rt.stufen(karte, auslagern=True, fein=True)}["qwen3.5-35b-a3b"]["sekunden_pro_seite"]
    assert fein < grob * 0.75, (fein, grob)


def test_server_moves_only_some_experts_when_told_how_many():
    from pathlib import Path
    args = " ".join(rt.server_args(Path("m.gguf"), 1, None, experten_ram=True, n_cpu_moe=24))
    assert "--n-cpu-moe 24" in args and "--cpu-moe" not in args.replace("--n-cpu-moe", "")
