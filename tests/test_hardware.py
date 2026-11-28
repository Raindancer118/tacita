from tacita.hardware import Hardware, KI_MODELLE, detect, suggest


def hw(**kw) -> Hardware:
    base = dict(cpu_name="Testprozessor", cores_logical=16, cores_physical=8, ram_gb=32.0, gpus=[],
                battery=False, on_battery=False, ollama=False, ollama_models=[])
    base.update(kw)
    return Hardware(**base)


def by_name(profiles):
    return {p["name"]: p for p in profiles}


def test_detect_runs_on_this_machine():
    h = detect(ollama_url="http://127.0.0.1:9")  # Port 9: nichts lauscht, darf nicht hängen
    assert h.cores_logical >= 1 and h.ram_gb > 0
    assert h.ollama is False


def test_desktop_without_gpu():
    res = suggest(hw())
    p = by_name(res["profiles"])
    assert set(p) == {"leistung", "ausgewogen", "sparsam"}
    assert res["recommended"] == "leistung"  # Desktop am Netz
    assert p["leistung"]["options"]["prozesse"] == 15
    assert p["ausgewogen"]["options"]["prozesse"] == 8
    assert p["sparsam"]["options"]["prozesse"] == 4
    assert all(x["options"]["ki_erkennung"] is True for x in p.values()), "KI bleibt an, sie trägt die Qualität"
    assert all(x["options"]["sprachmodell.aktiv"] is False for x in p.values()), "ohne Ollama kein Sprachmodell"


def test_small_laptop_on_battery():
    res = suggest(hw(cores_logical=4, cores_physical=2, ram_gb=8.0, battery=True, on_battery=True))
    p = by_name(res["profiles"])
    assert res["recommended"] == "sparsam"
    assert p["leistung"]["options"]["prozesse"] <= 4
    assert p["sparsam"]["options"]["prozesse"] == 1
    # wenig Arbeitsspeicher: kein großes KI-Modell vorschlagen
    assert all(x["options"]["ki_modell"] == "urchade/gliner_multi_pii-v1" for x in p.values())


def test_workers_are_limited_by_ram():
    res = suggest(hw(cores_logical=32, cores_physical=16, ram_gb=8.0))
    assert by_name(res["profiles"])["leistung"]["options"]["prozesse"] <= 8


def test_gpu_and_ollama_enable_the_language_model():
    res = suggest(hw(gpus=[{"name": "NVIDIA RTX 4070", "vram_gb": 12.0}], ollama=True,
                     ollama_models=["qwen3:8b", "qwen3:14b", "llama3.2:3b"]))
    p = by_name(res["profiles"])
    assert p["leistung"]["options"]["sprachmodell.aktiv"] is True
    assert p["leistung"]["options"]["sprachmodell.modell"] == "qwen3:14b"
    assert p["sparsam"]["options"]["sprachmodell.aktiv"] is False


def test_gpu_without_installed_model_gives_a_hint():
    res = suggest(hw(gpus=[{"name": "NVIDIA RTX 3060", "vram_gb": 12.0}], ollama=True, ollama_models=[]))
    lei = by_name(res["profiles"])["leistung"]
    assert lei["options"]["sprachmodell.aktiv"] is False
    assert any("ollama pull" in h for h in lei["hints"])


def test_catalog():
    ids = [m["id"] for m in KI_MODELLE]
    assert ids[0] == "urchade/gliner_multi_pii-v1"
    assert all({"id", "name", "size_mb", "languages", "note"} <= set(m) for m in KI_MODELLE)
