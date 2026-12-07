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
    assert all(x["options"]["sprachmodell.aktiv"] is False for x in p.values()), "nicht installiert: aus"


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


def test_profiles_use_the_builtin_model_ladder(monkeypatch):
    from tacita import llm_runtime as rt
    monkeypatch.setattr(rt, "installiert", lambda _id: True)
    res = suggest(hw(gpus=[{"name": "NVIDIA RTX 4070", "vram_gb": 12.0}]))
    p = by_name(res["profiles"])
    assert p["leistung"]["options"]["sprachmodell.aktiv"] is True
    assert p["leistung"]["options"]["sprachmodell.stufe"] == "auto", "das empfohlene Modell bleibt automatisch"
    assert p["ausgewogen"]["options"]["sprachmodell.stufe"] == "qwen3.5-9b"
    assert p["sparsam"]["options"]["sprachmodell.aktiv"] is False


def test_missing_model_gives_a_one_click_hint(monkeypatch):
    from tacita import llm_runtime as rt
    monkeypatch.setattr(rt, "installiert", lambda _id: False)
    lei = by_name(suggest(hw(gpus=[{"name": "NVIDIA RTX 3060", "vram_gb": 12.0}]))["profiles"])["leistung"]
    assert lei["options"]["sprachmodell.aktiv"] is False
    assert any("per Klick installierbar" in h for h in lei["hints"])


def test_catalog():
    ids = [m["id"] for m in KI_MODELLE]
    assert ids[0] == "urchade/gliner_multi_pii-v1"
    assert all({"id", "name", "size_mb", "languages", "note"} <= set(m) for m in KI_MODELLE)


def test_ki_ladder_runs_from_fast_to_thorough():
    from tacita.hardware import KI_STUFEN, STANDARD_MODELL, ZWEITMODELL, ki_stufe
    assert [s["id"] for s in KI_STUFEN] == ["schnell", "gruendlich"]
    assert KI_STUFEN[0]["options"] == {"ki_modell": STANDARD_MODELL, "ki_zweitmodell": ""}
    assert KI_STUFEN[1]["options"] == {"ki_modell": STANDARD_MODELL, "ki_zweitmodell": ZWEITMODELL["id"]}
    assert all(set(s["modelle"]) <= {STANDARD_MODELL, ZWEITMODELL["id"]} for s in KI_STUFEN)
    assert ki_stufe({"ki_modell": STANDARD_MODELL, "ki_zweitmodell": ZWEITMODELL["id"]}) == "gruendlich"
    assert ki_stufe({"ki_modell": STANDARD_MODELL, "ki_zweitmodell": ""}) == "schnell"
    assert ki_stufe({"ki_modell": "E3-JSI/gliner-multi-pii-domains-v1", "ki_zweitmodell": ""}) == ""


def test_graphics_memory_of_any_vendor_comes_from_the_registry():
    """Ohne nvidia-smi (AMD, Intel) kannte Tacita keinen Grafikspeicher und stufte jedes Sprachmodell als
    Prozessor-Modell ein. Windows führt ihn je Adapter als HardwareInformation.qwMemorySize."""
    from tacita.hardware import _parse_adapters

    out = ("AMD Radeon RX 7800 XT|17163091968\n"
           "Microsoft Basic Display Adapter|0\n"
           "Intel(R) UHD Graphics 770|2147483648\n"
           "AMD Radeon RX 7800 XT|17163091968\n"
           "Virtueller Adapter|\n")
    assert _parse_adapters(out) == [{"name": "AMD Radeon RX 7800 XT", "vram_gb": 16.0},
                                    {"name": "Intel(R) UHD Graphics 770", "vram_gb": 2.0},
                                    {"name": "Virtueller Adapter", "vram_gb": 0.0}]
