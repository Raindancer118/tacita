"""KI-Modelle auf der Grafikkarte: nur, wenn genug Grafikspeicher neben dem Sprachmodell frei bleibt."""
from tacita.beschleunigung import choose_device, pip_command


def test_cpu_without_cuda_or_when_switched_off():
    assert choose_device(enabled=True, cuda=False, total_gb=24, llm_gb=0) == "cpu"
    assert choose_device(enabled=False, cuda=True, total_gb=24, llm_gb=0) == "cpu"


def test_small_card_is_left_to_the_language_model():
    # Quadro T1000: 4 GB, das Sprachmodell (2,8 GB) läuft parallel
    assert choose_device(enabled=True, cuda=True, total_gb=4.0, llm_gb=2.8) == "cpu"
    # Turbo: Sprachmodell nur zum Gegenlesen danach, die Karte gehört der KI
    assert choose_device(enabled=True, cuda=True, total_gb=4.0, llm_gb=0) == "cuda"
    assert choose_device(enabled=True, cuda=True, total_gb=12.0, llm_gb=7.0) == "cuda"


def test_install_command_pins_the_same_torch_version():
    cmd = pip_command("/py", "2.15.0+cpu", "cu132")
    assert cmd[:4] == ["/py", "-m", "pip", "install"]
    assert "torch==2.15.0+cu132" in cmd
    assert "https://download.pytorch.org/whl/cu132" in cmd
    back = pip_command("/py", "2.15.0+cu132", "cpu")
    assert "torch==2.15.0+cpu" in back


def test_switch_off_or_missing_card_means_cpu(workspace, monkeypatch):
    from tacita import beschleunigung as b
    from tacita.config import load_settings, set_option
    monkeypatch.setattr(b, "nvidia_gb", lambda: 0.0)
    assert b.ki_device(load_settings(workspace)) == "cpu"
    monkeypatch.setattr(b, "nvidia_gb", lambda: 24.0)
    set_option(workspace, "ki_gpu", False)
    assert b.ki_device(load_settings(workspace)) == "cpu"


def test_status_does_not_load_torch():
    """Windows sperrt geladene DLLs: lädt die Engine torch schon für die Anzeige, kann pip es nicht ersetzen."""
    import subprocess
    import sys
    code = ("import sys; from tacita.beschleunigung import status; s = status(); "
            "print('torch' in sys.modules, s['paket'] in (True, False))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.split()
    assert out == ["False", "True"], out


def test_install_ignores_externally_managed_marker():
    """Die mitgelieferte Python (python-build-standalone) trägt EXTERNALLY-MANAGED. Ohne den Schalter bricht pip
    mit „See PEP 668“ ab (gemeldet am 14.12.2026). Die Laufzeit gehört allein Tacita, also darf pip hinein."""
    assert "--break-system-packages" in pip_command("/py", "2.15.0+cpu", "cu132")
