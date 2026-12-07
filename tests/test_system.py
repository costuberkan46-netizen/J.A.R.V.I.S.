import json

from jarvis.tools import gpu
from jarvis.tools.system import analyze, snapshot, top_processes


def test_snapshot_has_unambiguous_fields():
    d = snapshot()
    assert list(d)[0] == "findings"
    assert "uptime_since_boot_h" in d and "usage_percent" in d["cpu"] and "usage_percent" in d["memory"]


def test_analyze_flags_nearly_full_drive_first():
    d = {"disks": [{"mount": "H:\\", "free_gb": 554.1, "used_percent": 40.5, "total_gb": 931.5},
                   {"mount": "C:\\", "free_gb": 17.9, "used_percent": 98.1, "total_gb": 930.5}],
         "memory": {"usage_percent": 82}, "cpu": {"usage_percent": 10}}
    f = analyze(d)
    assert f[0]["severity"] == "high" and "C:\\" in f[0]["text"] and "17.9 GB" in f[0]["text"]
    assert any(x["severity"] == "medium" and "Arbeitsspeicher" in x["text"] for x in f)
    assert not any("H:" in x["text"] for x in f)


def test_analyze_quiet_system():
    assert analyze({"disks": [], "memory": {"usage_percent": 40}, "cpu": {"usage_percent": 5}}) == []


def test_top_processes_exclude_idle_and_are_normalized():
    for p in top_processes("cpu", 50):
        assert p["pid"] != 0 and p["name"].lower() != "system idle process"
        assert 0 <= p["cpu_percent"] <= 100


def test_gpu_parse_windows_output():
    raw = json.dumps({
        "name": "AMD Radeon RX 9060 XT",
        "engines": {"3D": 12.0, "Compute_0": 61.5, "Compute_1": 30.0, "Copy": 0.0, "VideoDecode": 0},
        "vram_used_bytes": 6 * 1024 ** 3,
        "vram_total_bytes": 16 * 1024 ** 3,
    })
    g = gpu.parse(raw)
    assert g["name"] == "AMD Radeon RX 9060 XT"
    assert g["busiest_engine"] == "Compute" and g["utilization_percent"] == 91.5
    assert g["vram_used_gb"] == 6.0 and g["vram_total_gb"] == 16.0


def test_gpu_parse_handles_binary_total_and_garbage():
    raw = json.dumps({"name": "X", "vram_total_bytes": list((8 * 1024 ** 3).to_bytes(8, "little"))})
    assert gpu.parse(raw)["vram_total_gb"] == 8.0
    assert gpu.parse("") is None and gpu.parse("[]") is None


def test_gpu_info_none_off_windows():
    import sys
    if sys.platform != "win32":
        assert gpu.gpu_info() is None


def test_gpu_query_ignores_stderr_and_decodes_utf8(monkeypatch):
    # PowerShell 5.1 schreibt Fortschritts-CLIXML in der OEM-Codepage nach stderr; das darf die Abfrage
    # nicht mehr scheitern lassen. stdout kommt als UTF-8.
    seen = {}

    class Result:
        stdout = json.dumps({"name": "Grafik für Tests", "vram_used_bytes": 1024 ** 3},
                            ensure_ascii=False).encode() + b"\r\n"

    def fake_run(cmd, **kw):
        seen.update(kw)
        return Result()

    monkeypatch.setattr(gpu.subprocess, "run", fake_run)
    g = gpu._query()
    assert g["name"] == "Grafik für Tests" and g["vram_used_gb"] == 1.0
    assert seen["stderr"] is gpu.subprocess.DEVNULL and not seen.get("text")


def test_build_info_reads_git_commit():
    import subprocess

    from jarvis.version import build_info
    b = build_info()
    assert b["version"] and b["folder"]
    head = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True,
                          cwd=b["path"]).stdout.strip()
    if head:  # nur prüfbar, wenn das Projekt ein Git-Checkout ist
        assert b["commit"] == head
